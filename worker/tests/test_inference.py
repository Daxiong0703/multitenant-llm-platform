from __future__ import annotations

import asyncio
import unittest

import httpx

from app.contracts import GenerationSpec, ModelSpec
from app.inference import OpenAICompatibleAdapter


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
        text = asyncio.run(
            adapter.generate(
                "question",
                ModelSpec(backend="openai_compatible", model="demo-model"),
                GenerationSpec(max_tokens=17, temperature=0.25),
            )
        )

        self.assertEqual("answer", text)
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


if __name__ == "__main__":
    unittest.main()
