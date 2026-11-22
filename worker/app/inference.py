from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import httpx

from .contracts import GenerationSpec, InferenceRuntime, ModelSpec


@dataclass(frozen=True, slots=True)
class InferenceOutput:
    text: str
    runtime: InferenceRuntime | None = None


class InferenceAdapter(Protocol):
    async def generate(
        self,
        prompt: str,
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> InferenceOutput: ...


@runtime_checkable
class BatchInferenceAdapter(Protocol):
    async def generate_batch(
        self,
        prompts: list[str],
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> list[InferenceOutput]: ...


class MockInferenceAdapter:
    """Deterministic adapter for local tests; it is not a language model."""

    async def generate(
        self,
        prompt: str,
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> InferenceOutput:
        del model, generation
        return InferenceOutput(prompt.strip())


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
    ) -> InferenceOutput:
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
        return InferenceOutput(content)


class NanoVllmAdapter:
    """Batch adapter for the companion Nano-vLLM scheduling service."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout_s: float = 300.0,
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
    ) -> InferenceOutput:
        return (await self.generate_batch([prompt], model, generation))[0]

    async def generate_batch(
        self,
        prompts: list[str],
        model: ModelSpec,
        generation: GenerationSpec,
    ) -> list[InferenceOutput]:
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = {
            "model": model.model,
            "prompts": prompts,
            "max_tokens": generation.max_tokens,
            "temperature": generation.temperature,
            "scheduler_policy": model.scheduler_policy,
        }
        async with httpx.AsyncClient(
            timeout=self._timeout_s,
            transport=self._transport,
        ) as client:
            response = await client.post(
                f"{self._base_url}/v1/generate-batch",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        raw_outputs = data.get("outputs") if isinstance(data, dict) else None
        if not isinstance(raw_outputs, list) or len(raw_outputs) != len(prompts):
            raise ValueError("invalid Nano-vLLM batch response shape")
        outputs: list[InferenceOutput] = []
        for item in raw_outputs:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise ValueError("invalid Nano-vLLM output item")
            try:
                runtime = InferenceRuntime.model_validate(item["runtime"])
            except (KeyError, TypeError, ValueError) as exception:
                raise ValueError("invalid Nano-vLLM runtime metrics") from exception
            if runtime.scheduler_policy != model.scheduler_policy:
                raise ValueError("Nano-vLLM response used a different scheduler policy")
            outputs.append(InferenceOutput(item["text"], runtime))
        return outputs
