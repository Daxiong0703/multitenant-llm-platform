from __future__ import annotations

import asyncio
import hashlib
import json
import statistics
from typing import Callable

from .contracts import InferenceItem, Prediction, TaskEnvelope, TaskResult, utc_now
from .inference import BatchInferenceAdapter, InferenceAdapter, InferenceOutput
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
                {
                    "item_id": prediction.item_id,
                    "text": prediction.text,
                    "metrics": prediction.metrics,
                }
                for prediction in predictions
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
    def __init__(
        self,
        backend_name: str,
        adapter: InferenceAdapter,
        *,
        max_item_concurrency: int = 1,
    ):
        if max_item_concurrency < 1:
            raise ValueError("max_item_concurrency must be positive")
        self._backend_name = backend_name
        self._adapter = adapter
        self._max_item_concurrency = max_item_concurrency

    async def process(self, task: TaskEnvelope) -> TaskResult:
        if task.model.backend != self._backend_name:
            raise PermanentTaskError(
                f"task requires backend {task.model.backend!r}, "
                f"worker provides {self._backend_name!r}"
            )
        started_at = utc_now()
        semaphore = asyncio.Semaphore(self._max_item_concurrency)

        def prediction(item: InferenceItem, output: InferenceOutput) -> Prediction:
            scores = {}
            if item.reference is not None:
                scores = {
                    metric: METRICS[metric](output.text, item.reference)
                    for metric in task.evaluation.metrics
                }
            return Prediction(
                item_id=item.item_id,
                text=output.text,
                metrics=scores,
                runtime=output.runtime,
            )

        if isinstance(self._adapter, BatchInferenceAdapter):
            outputs = await self._adapter.generate_batch(
                [item.prompt for item in task.items],
                task.model,
                task.generation,
            )
            if len(outputs) != len(task.items):
                raise ValueError("batch adapter returned an unexpected number of outputs")
            predictions = [
                prediction(item, output)
                for item, output in zip(task.items, outputs, strict=True)
            ]
        else:

            async def predict(item: InferenceItem) -> Prediction:
                async with semaphore:
                    output = await self._adapter.generate(
                        item.prompt,
                        task.model,
                        task.generation,
                    )
                return prediction(item, output)

            pending = [asyncio.create_task(predict(item)) for item in task.items]
            try:
                predictions = list(await asyncio.gather(*pending))
            except BaseException:
                # Stop sibling requests before the failed task is retried. Waiting
                # for every cancellation also prevents unfinished HTTP calls from
                # leaking into the next delivery attempt.
                for item_task in pending:
                    item_task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                raise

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
