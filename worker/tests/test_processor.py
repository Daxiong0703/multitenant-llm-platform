from __future__ import annotations

import asyncio
import copy
import unittest
from datetime import datetime, timezone
from uuid import UUID

from app.contracts import TaskEnvelope
from app.inference import MockInferenceAdapter
from app.processor import TaskProcessor, stable_result_sha256


TASK = {
    "schema_version": 1,
    "event_id": "00000000-0000-0000-0000-000000000001",
    "task_id": "00000000-0000-0000-0000-000000000002",
    "attempt_id": "00000000-0000-0000-0000-000000000003",
    "tenant_id": "00000000-0000-0000-0000-000000000004",
    "created_at": "2026-11-16T00:00:00Z",
    "model": {"backend": "mock", "model": "deterministic-echo"},
    "generation": {"max_tokens": 32, "temperature": 0.0},
    "evaluation": {"metrics": ["exact_match", "token_f1"]},
    "items": [
        {"item_id": "a", "prompt": "Hello, world!", "reference": "hello world"},
        {"item_id": "b", "prompt": "red blue", "reference": "red green"},
    ],
    "callback": {"path": "/internal/v1/attempts/results"},
}


class ProcessorTests(unittest.TestCase):
    def test_task_identity_metrics_and_digest_are_preserved(self) -> None:
        task = TaskEnvelope.model_validate(TASK)
        result = asyncio.run(
            TaskProcessor("mock", MockInferenceAdapter()).process(task)
        )

        self.assertEqual(result.task_id, UUID(TASK["task_id"]))
        self.assertEqual(result.tenant_id, UUID(TASK["tenant_id"]))
        self.assertEqual(len(result.predictions), 2)
        self.assertEqual(result.aggregate_metrics["exact_match"], 0.5)
        self.assertAlmostEqual(result.aggregate_metrics["token_f1"], 0.75)
        self.assertRegex(result.result_sha256, r"^[0-9a-f]{64}$")
        self.assertLessEqual(result.started_at, result.finished_at)
        self.assertEqual(result.started_at.tzinfo, timezone.utc)

    def test_backend_mismatch_is_rejected(self) -> None:
        payload = dict(TASK)
        payload["model"] = {
            "backend": "openai_compatible",
            "model": "should-not-run",
        }
        task = TaskEnvelope.model_validate(payload)
        with self.assertRaisesRegex(ValueError, "worker provides 'mock'"):
            asyncio.run(TaskProcessor("mock", MockInferenceAdapter()).process(task))

    def test_result_digest_covers_predictions_and_aggregate_metrics(self) -> None:
        task = TaskEnvelope.model_validate(TASK)
        result = asyncio.run(
            TaskProcessor("mock", MockInferenceAdapter()).process(task)
        )
        changed_metrics = dict(result.aggregate_metrics)
        changed_metrics["exact_match"] = 0.0
        self.assertNotEqual(
            result.result_sha256,
            stable_result_sha256(result.predictions, changed_metrics),
        )

        repeated = asyncio.run(
            TaskProcessor("mock", MockInferenceAdapter()).process(task)
        )
        self.assertEqual(result.result_sha256, repeated.result_sha256)

    def test_duplicate_item_ids_are_rejected(self) -> None:
        payload = copy.deepcopy(TASK)
        payload["items"][1]["item_id"] = payload["items"][0]["item_id"]
        with self.assertRaisesRegex(ValueError, "item_id values must be unique"):
            TaskEnvelope.model_validate(payload)


if __name__ == "__main__":
    unittest.main()
