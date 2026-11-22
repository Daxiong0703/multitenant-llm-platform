from __future__ import annotations

import asyncio
import json
import unittest

import httpx

from app.contracts import GenerationSpec, ModelSpec
from app.inference import NanoVllmAdapter, OpenAICompatibleAdapter


class OpenAICompatibleAdapterTests(unittest.TestCase):
    def test_request_contract_and_response_content(self) -> None:
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["path"] = request.url.path
            captured["authorization"] = request.headers.get("Authorization")
            captured["body"] = request.read().decode("utf-8")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "answer"}}]},
            )

        adapter = OpenAICompatibleAdapter(
            "https://provider.example/v1/",
            "secret",
            transport=httpx.MockTransport(handler),
        )
        output = asyncio.run(
            adapter.generate(
                "question",
                ModelSpec(backend="openai_compatible", model="demo-model"),
                GenerationSpec(max_tokens=17, temperature=0.25),
            )
        )

        self.assertEqual("answer", output.text)
        self.assertIsNone(output.runtime)
        self.assertEqual("/v1/chat/completions", captured["path"])
        self.assertEqual("Bearer secret", captured["authorization"])
        self.assertIn('"model":"demo-model"', str(captured["body"]))
        self.assertIn('"max_tokens":17', str(captured["body"]))

    def test_malformed_provider_response_is_rejected(self) -> None:
        adapter = OpenAICompatibleAdapter(
            "https://provider.example/v1",
            "secret",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"choices": []})
            ),
        )

        with self.assertRaisesRegex(ValueError, "invalid OpenAI-compatible response"):
            asyncio.run(
                adapter.generate(
                    "question",
                    ModelSpec(backend="openai_compatible", model="demo-model"),
                    GenerationSpec(),
                )
            )


class NanoVllmAdapterTests(unittest.TestCase):
    def test_batch_contract_auth_and_runtime_metrics(self) -> None:
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["path"] = request.url.path
            captured["authorization"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.read())
            return httpx.Response(
                200,
                json={
                    "outputs": [
                        {
                            "text": "first answer",
                            "runtime": {
                                "scheduler_policy": "latency",
                                "prompt_tokens": 5,
                                "output_tokens": 2,
                                "ttft_ms": 12.5,
                                "mean_itl_ms": 4.0,
                                "elapsed_ms": 16.5,
                                "peak_kv_blocks": 7,
                            },
                        },
                        {
                            "text": "second answer",
                            "runtime": {
                                "scheduler_policy": "latency",
                                "prompt_tokens": 6,
                                "output_tokens": 2,
                                "ttft_ms": 13.0,
                                "mean_itl_ms": None,
                                "elapsed_ms": 13.0,
                                "peak_kv_blocks": 7,
                            },
                        },
                    ]
                },
            )

        adapter = NanoVllmAdapter(
            "https://nano.example/",
            "nano-secret",
            transport=httpx.MockTransport(handler),
        )
        outputs = asyncio.run(
            adapter.generate_batch(
                ["first", "second"],
                ModelSpec(
                    backend="nano_vllm",
                    model="/models/Qwen3-0.6B",
                    scheduler_policy="latency",
                ),
                GenerationSpec(max_tokens=23, temperature=0.7),
            )
        )

        self.assertEqual("/v1/generate-batch", captured["path"])
        self.assertEqual("Bearer nano-secret", captured["authorization"])
        self.assertEqual(
            {
                "model": "/models/Qwen3-0.6B",
                "prompts": ["first", "second"],
                "max_tokens": 23,
                "temperature": 0.7,
                "scheduler_policy": "latency",
            },
            captured["body"],
        )
        self.assertEqual(["first answer", "second answer"], [item.text for item in outputs])
        self.assertEqual(12.5, outputs[0].runtime.ttft_ms)
        self.assertIsNone(outputs[1].runtime.mean_itl_ms)

    def test_response_policy_mismatch_is_rejected(self) -> None:
        adapter = NanoVllmAdapter(
            "https://nano.example",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json={
                        "outputs": [
                            {
                                "text": "answer",
                                "runtime": {
                                    "scheduler_policy": "balanced",
                                    "prompt_tokens": 1,
                                    "output_tokens": 1,
                                    "ttft_ms": 1.0,
                                    "mean_itl_ms": None,
                                    "elapsed_ms": 1.0,
                                    "peak_kv_blocks": 1,
                                },
                            }
                        ]
                    },
                )
            ),
        )

        with self.assertRaisesRegex(ValueError, "different scheduler policy"):
            asyncio.run(
                adapter.generate_batch(
                    ["prompt"],
                    ModelSpec(
                        backend="nano_vllm",
                        model="model",
                        scheduler_policy="latency",
                    ),
                    GenerationSpec(),
                )
            )

    def test_model_spec_rejects_scheduler_for_other_backends(self) -> None:
        with self.assertRaisesRegex(ValueError, "only configurable for nano_vllm"):
            ModelSpec(
                backend="mock",
                model="deterministic-echo",
                scheduler_policy="balanced",
            )


if __name__ == "__main__":
    unittest.main()
