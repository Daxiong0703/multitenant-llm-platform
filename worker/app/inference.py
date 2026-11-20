from __future__ import annotations

from typing import Protocol

import httpx

from .contracts import GenerationSpec, ModelSpec


class InferenceAdapter(Protocol):
    async def generate(
        self,
        prompt: str,
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> str: ...


class MockInferenceAdapter:
    """Deterministic adapter for local tests; it is not a language model."""

    async def generate(
        self,
        prompt: str,
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> str:
        del model, generation
        return prompt.strip()


class OpenAICompatibleAdapter:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout_s: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._transport = transport

    async def generate(
        self,
        prompt: str,
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> str:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload = {
            "model": model.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": generation.max_tokens,
            "temperature": generation.temperature,
        }
        async with httpx.AsyncClient(
            timeout=self._timeout_s,
            transport=self._transport,
        ) as client:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exception:
            raise ValueError("invalid OpenAI-compatible response shape") from exception
        if not isinstance(content, str):
            raise ValueError("OpenAI-compatible response content must be a string")
        return content
