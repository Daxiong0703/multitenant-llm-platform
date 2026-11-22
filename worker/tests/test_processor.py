from __future__ import annotations

import asyncio
import copy
import unittest
from datetime import datetime, timezone
from uuid import UUID

from app.contracts import InferenceRuntime, TaskEnvelope
from app.inference import InferenceOutput, MockInferenceAdapter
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

    def test_item_concurrency_is_bounded_and_result_order_is_stable(self) -> None:
        class RecordingAdapter:
            def __init__(self) -> None:
                self.active = 0
                self.peak = 0

            async def generate(self, prompt, model, generation) -> InferenceOutput:
                del model, generation
                self.active += 1
                self.peak = max(self.peak, self.active)
                try:
                    await asyncio.sleep(0.01)
                    return InferenceOutput(prompt)
                finally:
                    self.active -= 1

        payload = copy.deepcopy(TASK)
        payload["items"] = [
            {"item_id": f"item-{index}", "prompt": f"prompt-{index}"}
            for index in range(5)
        ]
        adapter = RecordingAdapter()
        result = asyncio.run(
            TaskProcessor(
                "mock",
                adapter,
                max_item_concurrency=2,
            ).process(TaskEnvelope.model_validate(payload))
        )

        self.assertEqual(2, adapter.peak)
        self.assertEqual(
            [f"item-{index}" for index in range(5)],
            [str(prediction.item_id) for prediction in result.predictions],
        )

    def test_item_failure_cancels_unfinished_siblings(self) -> None:
        class FailingAdapter:
            def __init__(self) -> None:
                self.started: list[str] = []
                self.cancelled: list[str] = []
                self.completed: list[str] = []
                self.active = 0

            async def generate(self, prompt, model, generation) -> InferenceOutput:
                del model, generation
                self.started.append(prompt)
                if prompt == "fail":
                    await asyncio.sleep(0.01)
                    raise RuntimeError("provider unavailable")
                self.active += 1
                try:
                    await asyncio.sleep(1)
                    self.completed.append(prompt)
                    return InferenceOutput(prompt)
                except asyncio.CancelledError:
                    self.cancelled.append(prompt)
                    raise
                finally:
                    self.active -= 1

        payload = copy.deepcopy(TASK)
        payload["items"] = [
            {"item_id": "failure", "prompt": "fail"},
            {"item_id": "in-flight", "prompt": "slow-1"},
            {"item_id": "waiting", "prompt": "slow-2"},
        ]
        adapter = FailingAdapter()

        with self.assertRaisesRegex(RuntimeError, "provider unavailable"):
            asyncio.run(
                TaskProcessor(
                    "mock",
                    adapter,
                    max_item_concurrency=2,
                ).process(TaskEnvelope.model_validate(payload))
            )

        self.assertEqual([], adapter.completed)
        self.assertEqual(0, adapter.active)
        self.assertEqual(
            set(adapter.started) - {"fail"},
            set(adapter.cancelled),
        )
        self.assertGreaterEqual(len(adapter.cancelled), 1)

    def test_batch_adapter_is_used_and_runtime_is_not_hashed(self) -> None:
        class RecordingBatchAdapter:
            def __init__(self, ttft_ms: float) -> None:
                self.ttft_ms = ttft_ms
                self.calls: list[list[str]] = []

            async def generate_batch(self, prompts, model, generation):
                del generation
                self.calls.append(prompts)
                return [
                    InferenceOutput(
                        text=prompt.upper(),
                        runtime=InferenceRuntime(
                            scheduler_policy=model.scheduler_policy,
                            prompt_tokens=2,
                            output_tokens=1,
                            ttft_ms=self.ttft_ms,
                            mean_itl_ms=None,
                            elapsed_ms=self.ttft_ms,
                            peak_kv_blocks=3,
                        ),
                    )
                    for prompt in prompts
                ]

        payload = copy.deepcopy(TASK)
        payload["model"] = {
            "backend": "nano_vllm",
            "model": "local-model",
            "scheduler_policy": "balanced",
        }
        task = TaskEnvelope.model_validate(payload)
        first_adapter = RecordingBatchAdapter(10.0)
        first = asyncio.run(TaskProcessor("nano_vllm", first_adapter).process(task))
        second = asyncio.run(
            TaskProcessor("nano_vllm", RecordingBatchAdapter(99.0)).process(task)
        )

        self.assertEqual([["Hello, world!", "red blue"]], first_adapter.calls)
        self.assertEqual("HELLO, WORLD!", first.predictions[0].text)
        self.assertEqual(10.0, first.predictions[0].runtime.ttft_ms)
        self.assertEqual(first.result_sha256, second.result_sha256)


if __name__ == "__main__":
    unittest.main()
