from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from smoke import local_setting, request_json, wait_for_task


PROJECT = Path(__file__).resolve().parents[1]


def compose(*arguments: str, capture: bool = False) -> str:
    result = subprocess.run(
        ["docker", "compose", *arguments],
        cwd=PROJECT,
        check=True,
        text=True,
        capture_output=capture,
    )
    return result.stdout if capture else ""


def redis(*arguments: str) -> str:
    password = local_setting("REDIS_PASSWORD", "llm")
    return compose(
        "exec",
        "-T",
        "-e",
        f"REDISCLI_AUTH={password}",
        "redis",
        "redis-cli",
        "--raw",
        *arguments,
        capture=True,
    ).strip()


def wait_for_membership(key: str, task_id: str, expected: bool, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        present = redis("SISMEMBER", key, task_id) == "1"
        if present == expected:
            return
        time.sleep(0.5)
    state = "present" if expected else "absent"
    raise TimeoutError(f"task {task_id} did not become {state} in Redis")


def wait_for_dispatched(
    base_url: str,
    api_key: str,
    task_id: str,
    timeout: float,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, task = request_json(
            "GET",
            f"{base_url}/api/v1/tasks/{task_id}",
            {"X-Api-Key": api_key},
        )
        status = str(task["status"])
        if status == "DISPATCHED":
            return
        if status in {"COMPLETED", "FAILED"}:
            raise RuntimeError(f"task reached {status} while the worker was stopped")
        time.sleep(0.25)
    raise TimeoutError("task did not reach DISPATCHED")


def main() -> None:
    port = local_setting("CONTROL_PLANE_PORT", "18080")
    parser = argparse.ArgumentParser(
        description="Verify MySQL-to-Redis quota reconciliation with deliberate drift"
    )
    parser.add_argument("--base-url", default=f"http://127.0.0.1:{port}")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    task_id: str | None = None
    key: str | None = None
    started = time.monotonic()
    try:
        compose("stop", "worker")
        request_body = {
            "model": {"backend": "mock", "model": "deterministic-echo"},
            "generation": {"max_tokens": 16, "temperature": 0.0},
            "evaluation": {"metrics": ["exact_match"]},
            "items": [
                {
                    "item_id": "quota-reconcile",
                    "prompt": "quota reconcile",
                    "reference": "quota reconcile",
                }
            ],
        }
        _, submitted = request_json(
            "POST",
            f"{args.base_url}/api/v1/tasks",
            {
                "X-Api-Key": args.api_key,
                "Idempotency-Key": f"quota-reconcile-{uuid4()}",
            },
            request_body,
        )
        task_id = str(submitted["id"])
        tenant_id = str(submitted["tenant_id"])
        key = f"quota:v2:tenant:{tenant_id}:active-task-ids"
        wait_for_dispatched(args.base_url, args.api_key, task_id, args.timeout)

        redis("SREM", key, task_id)
        wait_for_membership(key, task_id, True, args.timeout)

        compose("start", "worker")
        wait_for_task(
            args.base_url,
            args.api_key,
            task_id,
            "COMPLETED",
            args.timeout,
        )

        redis("SADD", key, task_id)
        wait_for_membership(key, task_id, False, args.timeout)

        print(
            json.dumps(
                {
                    "checks": {
                        "missing_active_reservation_restored": True,
                        "terminal_reservation_removed": True,
                    },
                    "task_id": task_id,
                    "elapsed_s": time.monotonic() - started,
                },
                indent=2,
            ),
            flush=True,
        )
    finally:
        compose("start", "worker")


if __name__ == "__main__":
    main()
