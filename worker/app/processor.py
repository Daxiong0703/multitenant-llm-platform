from __future__ import annotations

import hashlib
import json
import statistics
from typing import Callable

from .contracts import Prediction, TaskEnvelope, TaskResult, utc_now
from .inference import InferenceAdapter
from .metrics import exact_match, token_f1


METRICS: dict[str, Callable[[str, str], float]] = {
    "exact_match": exact_match,
    "token_f1": token_f1,
}


def stable_result_sha256(
    predictions: list[Prediction],
    aggregate_metrics: dict[str, float],
) -> str:
    """Hash deterministic result content while excluding retry timestamps."""
    canonical = json.dumps(
        {
            "aggregate_metrics": aggregate_metrics,
            "predictions": [
                prediction.model_dump(mode="json") for prediction in predictions
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class PermanentTaskError(ValueError):
    """A valid envelope that this worker can never execute."""


class TaskProcessor:
    def __init__(self, backend_name: str, adapter: InferenceAdapter):
        self._backend_name = backend_name
        self._adapter = adapter

    async def process(self, task: TaskEnvelope) -> TaskResult:
        if task.model.backend != self._backend_name:
            raise PermanentTaskError(
                f"task requires backend {task.model.backend!r}, "
                f"worker provides {self._backend_name!r}"
            )
        started_at = utc_now()
        predictions: list[Prediction] = []
        for item in task.items:
            text = await self._adapter.generate(
                item.prompt,
                task.model,
                task.generation,
            )
            scores = {}
            if item.reference is not None:
                scores = {
                    metric: METRICS[metric](text, item.reference)
                    for metric in task.evaluation.metrics
                }
            predictions.append(
                Prediction(item_id=item.item_id, text=text, metrics=scores)
            )

        aggregate = {}
        for metric in task.evaluation.metrics:
            values = [
                prediction.metrics[metric]
                for prediction in predictions
                if metric in prediction.metrics
            ]
            if values:
                aggregate[metric] = statistics.fmean(values)

        return TaskResult(
            event_id=task.event_id,
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            tenant_id=task.tenant_id,
            started_at=started_at,
            finished_at=utc_now(),
            predictions=predictions,
            aggregate_metrics=aggregate,
            result_sha256=stable_result_sha256(predictions, aggregate),
        )
