from __future__ import annotations

import hmac
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Header, HTTPException, Response, status

from .config import Settings
from .contracts import TaskEnvelope, TaskResult
from .inference import MockInferenceAdapter, NanoVllmAdapter, OpenAICompatibleAdapter
from .processor import TaskProcessor
from .telemetry import WorkerMetrics


def build_processor(settings: Settings) -> TaskProcessor:
    if settings.model_backend == "mock":
        return TaskProcessor(
            "mock",
            MockInferenceAdapter(),
            max_item_concurrency=settings.item_concurrency,
        )
    if settings.model_backend == "openai_compatible":
        if not settings.openai_base_url or not settings.openai_api_key:
            raise RuntimeError(
                "OPENAI_BASE_URL and OPENAI_API_KEY are required for openai_compatible"
            )
        return TaskProcessor(
            "openai_compatible",
            OpenAICompatibleAdapter(
                settings.openai_base_url,
                settings.openai_api_key,
            ),
            max_item_concurrency=settings.item_concurrency,
        )
    if settings.model_backend == "nano_vllm":
        if not settings.nano_vllm_base_url:
            raise RuntimeError("NANOVLLM_BASE_URL is required for nano_vllm")
        return TaskProcessor(
            "nano_vllm",
            NanoVllmAdapter(
                settings.nano_vllm_base_url,
                settings.nano_vllm_api_key,
            ),
            max_item_concurrency=settings.item_concurrency,
        )
    raise RuntimeError(f"unsupported MODEL_BACKEND: {settings.model_backend}")


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or Settings.from_env()
    processor = build_processor(resolved)
    metrics = WorkerMetrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        consumer = None
        if resolved.consumer_enabled:
            from .consumer import RabbitTaskConsumer

            consumer = RabbitTaskConsumer(resolved, processor, metrics)
            await consumer.start()
        app.state.consumer = consumer
        try:
            yield
        finally:
            if consumer is not None:
                await consumer.close()

    app = FastAPI(
        title="Multi-tenant LLM Worker",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.processor = processor
    app.state.metrics = metrics

    def require_internal_token(
        x_internal_token: str = Header(alias="X-Internal-Token"),
    ) -> None:
        if not hmac.compare_digest(x_internal_token, resolved.internal_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid internal token",
            )

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "UP", "service": resolved.service_name}

    @app.get("/health/ready")
    async def ready() -> dict[str, str]:
        consumer = getattr(app.state, "consumer", None)
        if resolved.consumer_enabled and (consumer is None or not consumer.ready):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="RabbitMQ consumer is not ready",
            )
        return {"status": "UP", "backend": resolved.model_backend}

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        return Response(
            metrics.render(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    @app.post(
        "/internal/v1/run-once",
        response_model=TaskResult,
        dependencies=[Depends(require_internal_token)],
    )
    async def run_once(task: TaskEnvelope) -> TaskResult:
        started = time.perf_counter()
        metrics.started()
        outcome = "run_once_error"
        try:
            result = await processor.process(task)
            outcome = "run_once_completed"
            return result
        finally:
            metrics.finished(
                outcome,
                len(task.items),
                time.perf_counter() - started,
            )

    return app


app = create_app()
