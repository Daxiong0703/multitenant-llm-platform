from __future__ import annotations

import httpx

from .contracts import TaskEnvelope, TaskResult


class ControlPlaneResultSink:
    def __init__(self, base_url: str, token: str, timeout_s: float = 30.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout_s = timeout_s

    async def send(self, task: TaskEnvelope, result: TaskResult) -> None:
        headers = {
            "X-Worker-Token": self._token,
            "Idempotency-Key": str(task.attempt_id),
        }
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            response = await client.post(
                f"{self._base_url}{task.callback.path}",
                headers=headers,
                json=result.model_dump(mode="json"),
            )
            response.raise_for_status()
