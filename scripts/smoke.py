from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from uuid import uuid4


def request_json(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
    *,
    allow_http_error: bool = False,
) -> tuple[int, dict[str, object]]:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        if allow_http_error:
            try:
                parsed = json.loads(detail)
            except json.JSONDecodeError:
                parsed = {"detail": detail}
            return error.code, parsed
        raise RuntimeError(f"{method} {url} returned {error.code}: {detail}") from error


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end Docker Compose smoke test")
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--other-api-key", default="dev-tenant-b-key")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    deadline = time.monotonic() + args.timeout
    readiness_url = f"{args.base_url}/actuator/health/readiness"
    while True:
        try:
            status_code, health = request_json("GET", readiness_url)
            if status_code == 200 and health.get("status") == "UP":
                break
        except (OSError, RuntimeError, TimeoutError):
            pass
        if time.monotonic() >= deadline:
            raise TimeoutError("control plane did not become ready")
        time.sleep(0.5)

    headers = {
        "X-Api-Key": args.api_key,
        "Idempotency-Key": f"smoke-{uuid4()}",
    }
    task_request = {
        "model": {"backend": "mock", "model": "deterministic-echo"},
        "generation": {"max_tokens": 32, "temperature": 0.0},
        "evaluation": {"metrics": ["exact_match", "token_f1"]},
        "items": [
            {
                "item_id": "hello",
                "prompt": "Hello, world!",
                "reference": "hello world",
            },
            {
                "item_id": "colors",
                "prompt": "red blue",
                "reference": "red green",
            },
        ],
    }
    _, submitted = request_json(
        "POST",
        f"{args.base_url}/api/v1/tasks",
        headers,
        task_request,
    )
    task_id = str(submitted["id"])

    _, replayed = request_json(
        "POST",
        f"{args.base_url}/api/v1/tasks",
        headers,
        task_request,
    )
    if replayed.get("id") != task_id:
        raise RuntimeError("same idempotency key and request created another task")

    conflicting_request = json.loads(json.dumps(task_request))
    conflicting_request["generation"]["max_tokens"] = 31
    conflict_status, _ = request_json(
        "POST",
        f"{args.base_url}/api/v1/tasks",
        headers,
        conflicting_request,
        allow_http_error=True,
    )
    if conflict_status != 409:
        raise RuntimeError(
            f"different request with the same idempotency key returned {conflict_status}"
        )

    isolation_status, _ = request_json(
        "GET",
        f"{args.base_url}/api/v1/tasks/{task_id}",
        {"X-Api-Key": args.other_api_key},
        allow_http_error=True,
    )
    if isolation_status != 404:
        raise RuntimeError(
            f"another tenant could access the task: HTTP {isolation_status}"
        )

    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        _, task = request_json(
            "GET",
            f"{args.base_url}/api/v1/tasks/{task_id}",
            {"X-Api-Key": args.api_key},
        )
        if task["status"] == "COMPLETED":
            result = task["result"]
            metrics = result["aggregate_metrics"]
            if metrics["exact_match"] != 0.5 or metrics["token_f1"] != 0.75:
                raise RuntimeError(f"unexpected metrics: {metrics}")
            print(
                json.dumps(
                    {
                        "checks": {
                            "idempotent_replay_reused_task": True,
                            "idempotency_conflict_returned_409": True,
                            "other_tenant_received_404": True,
                            "expected_metrics_matched": True,
                        },
                        "task": task,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return
        if task["status"] in {"FAILED", "DEAD_LETTERED"}:
            raise RuntimeError(f"task entered terminal failure: {task}")
        time.sleep(0.5)
    raise TimeoutError(f"task {task_id} did not finish within {args.timeout}s")


if __name__ == "__main__":
    main()
