from __future__ import annotations

import os
from dataclasses import dataclass


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    service_name: str
    internal_token: str
    callback_token: str
    control_plane_base_url: str
    rabbitmq_url: str | None
    rabbitmq_host: str
    rabbitmq_port: int
    rabbitmq_user: str
    rabbitmq_password: str
    rabbitmq_vhost: str
    task_exchange: str
    task_queue: str
    task_routing_key: str
    retry_exchange: str
    retry_queue: str
    retry_routing_key: str
    dead_letter_exchange: str
    dead_letter_queue: str
    dead_routing_key: str
    retry_limit: int
    retry_delay_ms: int
    prefetch_count: int
    item_concurrency: int
    consumer_enabled: bool
    model_backend: str
    openai_base_url: str | None
    openai_api_key: str | None
    nano_vllm_base_url: str | None
    nano_vllm_api_key: str | None

    def __post_init__(self) -> None:
        if self.retry_limit < 0:
            raise ValueError("TASK_RETRY_LIMIT must not be negative")
        if self.retry_delay_ms < 1:
            raise ValueError("TASK_RETRY_DELAY_MS must be positive")
        if self.prefetch_count < 1:
            raise ValueError("WORKER_PREFETCH_COUNT must be positive")
        if self.item_concurrency < 1:
            raise ValueError("WORKER_ITEM_CONCURRENCY must be positive")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            service_name=os.getenv("SERVICE_NAME", "llm-worker"),
            internal_token=os.getenv("WORKER_INTERNAL_TOKEN", "dev-worker-token"),
            callback_token=os.getenv("CONTROL_PLANE_WORKER_TOKEN", "dev-control-token"),
            control_plane_base_url=os.getenv(
                "CONTROL_PLANE_BASE_URL", "http://control-plane:8080"
            ).rstrip("/"),
            rabbitmq_url=os.getenv("RABBITMQ_URL") or None,
            rabbitmq_host=os.getenv("RABBITMQ_HOST", "rabbitmq"),
            rabbitmq_port=int(os.getenv("RABBITMQ_PORT", "5672")),
            rabbitmq_user=os.getenv("RABBITMQ_USER", "llm"),
            rabbitmq_password=os.getenv("RABBITMQ_PASSWORD", "llm"),
            rabbitmq_vhost=os.getenv("RABBITMQ_VHOST", "llm"),
            task_exchange=os.getenv("TASK_EXCHANGE", "llm.tasks"),
            task_queue=os.getenv("TASK_QUEUE", "llm.tasks.v1"),
            task_routing_key=os.getenv("TASK_ROUTING_KEY", "task.run"),
            retry_exchange=os.getenv("RETRY_EXCHANGE", "llm.tasks.retry"),
            retry_queue=os.getenv("RETRY_QUEUE", "llm.tasks.retry.v1"),
            retry_routing_key=os.getenv("RETRY_ROUTING_KEY", "task.retry"),
            dead_letter_exchange=os.getenv("DLX_EXCHANGE", "llm.tasks.dlx"),
            dead_letter_queue=os.getenv("DLQ_QUEUE", "llm.tasks.dlq.v1"),
            dead_routing_key=os.getenv("DLQ_ROUTING_KEY", "task.dead"),
            retry_limit=int(os.getenv("TASK_RETRY_LIMIT", "3")),
            retry_delay_ms=int(os.getenv("TASK_RETRY_DELAY_MS", "5000")),
            prefetch_count=int(os.getenv("WORKER_PREFETCH_COUNT", "1")),
            item_concurrency=int(os.getenv("WORKER_ITEM_CONCURRENCY", "4")),
            consumer_enabled=_as_bool(os.getenv("CONSUMER_ENABLED"), True),
            model_backend=os.getenv("MODEL_BACKEND", "mock"),
            openai_base_url=os.getenv("OPENAI_BASE_URL"),
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            nano_vllm_base_url=os.getenv("NANOVLLM_BASE_URL"),
            nano_vllm_api_key=os.getenv("NANOVLLM_API_KEY"),
        )
