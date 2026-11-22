from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


MetricName = Literal["exact_match", "token_f1"]
MetricValue = Annotated[float, Field(ge=0.0, le=1.0)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InferenceItem(StrictModel):
    item_id: str = Field(min_length=1, max_length=128)
    prompt: str = Field(min_length=1, max_length=32_768)
    reference: str | None = Field(default=None, max_length=32_768)


class ModelSpec(StrictModel):
    backend: Literal["mock", "openai_compatible", "nano_vllm"] = "mock"
    model: str = Field(min_length=1, max_length=255)
    scheduler_policy: Literal["upstream", "latency", "balanced"] = "upstream"

    @model_validator(mode="after")
    def scheduler_policy_matches_backend(self) -> "ModelSpec":
        if self.backend != "nano_vllm" and self.scheduler_policy != "upstream":
            raise ValueError("scheduler_policy is only configurable for nano_vllm")
        return self


class GenerationSpec(StrictModel):
    max_tokens: int = Field(default=128, ge=1, le=4096)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class EvaluationSpec(StrictModel):
    metrics: list[MetricName] = Field(
        default_factory=lambda: ["exact_match", "token_f1"],
        min_length=1,
        max_length=2,
    )

    @model_validator(mode="after")
    def metrics_are_unique(self) -> "EvaluationSpec":
        if len(self.metrics) != len(set(self.metrics)):
            raise ValueError("evaluation metrics must be unique")
        return self


class CallbackSpec(StrictModel):
    # Only an internal relative path is accepted. The host comes from trusted
    # worker configuration so a forged queue message cannot turn this into SSRF.
    path: str = Field(
        default="/internal/v1/attempts/results",
        pattern=r"^/internal/v1/attempts/results$",
    )


class TaskEnvelope(StrictModel):
    schema_version: Literal[1] = 1
    event_id: UUID
    task_id: UUID
    attempt_id: UUID
    tenant_id: UUID
    created_at: datetime
    model: ModelSpec
    generation: GenerationSpec = Field(default_factory=GenerationSpec)
    evaluation: EvaluationSpec = Field(default_factory=EvaluationSpec)
    items: list[InferenceItem] = Field(min_length=1, max_length=100)
    callback: CallbackSpec

    @model_validator(mode="after")
    def item_ids_are_unique(self) -> "TaskEnvelope":
        item_ids = [item.item_id for item in self.items]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("item_id values must be unique within a task")
        if self.created_at.utcoffset() is None:
            raise ValueError("created_at must include a timezone")
        return self


class InferenceRuntime(StrictModel):
    scheduler_policy: Literal["upstream", "latency", "balanced"]
    prompt_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    ttft_ms: float = Field(ge=0.0)
    mean_itl_ms: float | None = Field(default=None, ge=0.0)
    elapsed_ms: float = Field(ge=0.0)
    peak_kv_blocks: int | None = Field(default=None, ge=0)


class Prediction(StrictModel):
    item_id: str = Field(min_length=1, max_length=128)
    text: str
    metrics: dict[MetricName, MetricValue] = Field(max_length=2)
    runtime: InferenceRuntime | None = None


class TaskResult(StrictModel):
    schema_version: Literal[1] = 1
    event_id: UUID
    task_id: UUID
    attempt_id: UUID
    tenant_id: UUID
    status: Literal["COMPLETED"] = "COMPLETED"
    started_at: datetime
    finished_at: datetime
    predictions: list[Prediction] = Field(min_length=1, max_length=100)
    aggregate_metrics: dict[MetricName, MetricValue] = Field(max_length=2)
    result_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def result_is_consistent(self) -> "TaskResult":
        if self.started_at.utcoffset() is None or self.finished_at.utcoffset() is None:
            raise ValueError("result timestamps must include a timezone")
        if self.finished_at < self.started_at:
            raise ValueError("finished_at must not precede started_at")
        item_ids = [prediction.item_id for prediction in self.predictions]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("prediction item_id values must be unique")
        return self


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
