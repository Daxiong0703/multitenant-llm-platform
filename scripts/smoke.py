from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


TERMINAL_TASK_STATES = {"COMPLETED", "FAILED", "DEAD_LETTERED"}


def local_setting(name: str, default: str) -> str:
    value = os.getenv(name)
    if value:
        return value
    env_file = Path(__file__).resolve().parents[1] / ".env"
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return default
    prefix = f"{name}="
    for raw_line in lines:
        line = raw_line.strip()
        if not line.startswith(prefix):
            continue
        value = line[len(prefix) :].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value or default
    return default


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


def wait_for_task(
    base_url: str,
    api_key: str,
    task_id: str,
    expected_status: str,
    timeout: float,
) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    last_status = "unknown"
    while time.monotonic() < deadline:
        _, task = request_json(
            "GET",
            f"{base_url}/api/v1/tasks/{task_id}",
            {"X-Api-Key": api_key},
        )
        last_status = str(task["status"])
        if last_status == expected_status:
            return task
        if last_status in TERMINAL_TASK_STATES:
            raise RuntimeError(
                f"task {task_id} reached {last_status}, expected {expected_status}: {task}"
            )
        time.sleep(0.5)
    raise TimeoutError(
        f"task {task_id} remained {last_status}; expected {expected_status} "
        f"within {timeout}s"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end Docker Compose smoke test")
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--other-api-key", default="dev-tenant-b-key")
    parser.add_argument(
        "--worker-token",
        default=local_setting("CONTROL_PLANE_WORKER_TOKEN", "dev-control-token"),
        help="Internal callback token; defaults to the environment or local .env file",
    )
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument(
        "--skip-failure-path",
        action="store_true",
        help="Skip DLQ/failure/quota-release checks for non-mock deployments",
    )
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

    task = wait_for_task(
        args.base_url,
        args.api_key,
        task_id,
        "COMPLETED",
        args.timeout,
    )
    result = task["result"]
    metrics = result["aggregate_metrics"]
    if metrics["exact_match"] != 0.5 or metrics["token_f1"] != 0.75:
        raise RuntimeError(f"unexpected metrics: {metrics}")

    _, own_page = request_json(
        "GET",
        f"{args.base_url}/api/v1/tasks?status=COMPLETED&page=0&size=100",
        {"X-Api-Key": args.api_key},
    )
    own_ids = {str(item["id"]) for item in own_page["items"]}
    if task_id not in own_ids:
        raise RuntimeError("completed task is missing from the tenant task list")
    _, other_page = request_json(
        "GET",
        f"{args.base_url}/api/v1/tasks?page=0&size=100",
        {"X-Api-Key": args.other_api_key},
    )
    other_ids = {str(item["id"]) for item in other_page["items"]}
    if task_id in other_ids:
        raise RuntimeError("another tenant could see the task in its task list")

    checks = {
        "idempotent_replay_reused_task": True,
        "idempotency_conflict_returned_409": True,
        "other_tenant_received_404": True,
        "expected_metrics_matched": True,
        "task_list_is_filtered_and_tenant_scoped": True,
    }
    failed_tasks: list[dict[str, object]] = []
    recovery_task: dict[str, object] | None = None
    if not args.skip_failure_path:
        failure_request = json.loads(json.dumps(task_request))
        failure_request["model"] = {
            "backend": "openai_compatible",
            "model": "unsupported-by-mock-worker",
        }
        # Two failures would fill this development tenant's quota if the DLQ
        # reconciliation path forgot to release either reservation.
        for index in range(2):
            failure_headers = {
                "X-Api-Key": args.api_key,
                "Idempotency-Key": f"smoke-failure-{index}-{uuid4()}",
            }
            _, failed_submission = request_json(
                "POST",
                f"{args.base_url}/api/v1/tasks",
                failure_headers,
                failure_request,
            )
            failed_task = wait_for_task(
                args.base_url,
                args.api_key,
                str(failed_submission["id"]),
                "FAILED",
                args.timeout,
            )
            if "permanent task error" not in str(failed_task.get("error_message")):
                raise RuntimeError(
                    f"failed task did not retain its DLQ reason: {failed_task}"
                )
            failed_tasks.append(failed_task)

        # A callback that was already in flight when the DLQ decision committed
        # must not resurrect a failed task or release the aggregate quota twice.
        failed_task = failed_tasks[0]
        callback_time = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        late_result = {
            "schema_version": 1,
            "event_id": str(uuid4()),
            "task_id": failed_task["id"],
            "attempt_id": failed_task["current_attempt_id"],
            "tenant_id": failed_task["tenant_id"],
            "status": "COMPLETED",
            "started_at": callback_time,
            "finished_at": callback_time,
            "predictions": [
                {
                    "item_id": "hello",
                    "text": "Hello, world!",
                    "metrics": {"exact_match": 1.0, "token_f1": 1.0},
                },
                {
                    "item_id": "colors",
                    "text": "red blue",
                    "metrics": {"exact_match": 0.0, "token_f1": 0.5},
                },
            ],
            "aggregate_metrics": {"exact_match": 0.5, "token_f1": 0.75},
            "result_sha256": "0" * 64,
        }
        callback_status, _ = request_json(
            "POST",
            f"{args.base_url}/internal/v1/attempts/results",
            {
                "X-Worker-Token": args.worker_token,
                "Idempotency-Key": str(failed_task["current_attempt_id"]),
            },
            late_result,
            allow_http_error=True,
        )
        if callback_status != 409:
            raise RuntimeError(
                f"late callback for failed task returned {callback_status}, expected 409"
            )
        _, still_failed = request_json(
            "GET",
            f"{args.base_url}/api/v1/tasks/{failed_task['id']}",
            {"X-Api-Key": args.api_key},
        )
        if still_failed.get("status") != "FAILED":
            raise RuntimeError(f"late callback resurrected failed task: {still_failed}")

        recovery_headers = {
            "X-Api-Key": args.api_key,
            "Idempotency-Key": f"smoke-recovery-{uuid4()}",
        }
        _, recovery_submission = request_json(
            "POST",
            f"{args.base_url}/api/v1/tasks",
            recovery_headers,
            task_request,
        )
        recovery_task = wait_for_task(
            args.base_url,
            args.api_key,
            str(recovery_submission["id"]),
            "COMPLETED",
            args.timeout,
        )
        checks["dead_letters_marked_failed"] = True
        checks["late_callback_cannot_overwrite_failure"] = True
        checks["failed_task_quota_released"] = True

    print(
        json.dumps(
            {
                "checks": checks,
                "task": task,
                "failed_task_ids": [failed["id"] for failed in failed_tasks],
                "recovery_task_id": (
                    recovery_task["id"] if recovery_task is not None else None
                ),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
