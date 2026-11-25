from __future__ import annotations

import argparse
import json
import string
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


TERMINAL_TASK_STATES = {"COMPLETED", "FAILED", "DEAD_LETTERED"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def request_json(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    *,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            **(headers or {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"{method} {url} returned HTTP {error.code}: {detail}"
        ) from error


def wait_until_ready(url: str, timeout: float, expected_status: str) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            status_code, health = request_json("GET", url)
            if status_code == 200 and health.get("status") == expected_status:
                return health
            last_error = f"HTTP {status_code}: {health}"
        except (OSError, RuntimeError, TimeoutError) as error:
            last_error = str(error)
        time.sleep(0.5)
    raise TimeoutError(f"{url} did not become ready: {last_error}")


def wait_for_task(
    base_url: str,
    api_key: str,
    task_id: str,
    timeout: float,
) -> tuple[dict[str, Any], list[str]]:
    deadline = time.monotonic() + timeout
    observed_states: list[str] = []
    while time.monotonic() < deadline:
        _, task = request_json(
            "GET",
            f"{base_url}/api/v1/tasks/{task_id}",
            {"X-Api-Key": api_key},
        )
        status = str(task.get("status", "UNKNOWN"))
        if not observed_states or observed_states[-1] != status:
            observed_states.append(status)
        if status == "COMPLETED":
            return task, observed_states
        if status in TERMINAL_TASK_STATES:
            raise RuntimeError(f"task {task_id} reached {status}: {task}")
        time.sleep(0.25)
    raise TimeoutError(
        f"task {task_id} did not complete in {timeout:.1f}s; "
        f"observed states: {observed_states}"
    )


def validate_result(
    task: dict[str, Any],
    expected_item_ids: list[str],
    expected_policy: str,
) -> dict[str, bool]:
    if task.get("status") != "COMPLETED":
        raise RuntimeError(f"task is not completed: {task.get('status')}")
    if task.get("model_backend") != "nano_vllm":
        raise RuntimeError(
            f"task did not use the Nano-vLLM backend: {task.get('model_backend')}"
        )
    result = task.get("result")
    if not isinstance(result, dict):
        raise RuntimeError(f"completed task has no structured result: {task}")
    predictions = result.get("predictions")
    if not isinstance(predictions, list):
        raise RuntimeError(f"result has no predictions list: {result}")

    returned_ids = [prediction.get("item_id") for prediction in predictions]
    if returned_ids != expected_item_ids:
        raise RuntimeError(
            f"prediction IDs/order mismatch: expected {expected_item_ids}, got {returned_ids}"
        )

    for prediction in predictions:
        runtime = prediction.get("runtime")
        if not isinstance(runtime, dict):
            raise RuntimeError(f"prediction is missing Nano-vLLM runtime data: {prediction}")
        if runtime.get("scheduler_policy") != expected_policy:
            raise RuntimeError(
                "runtime scheduler policy mismatch: "
                f"expected {expected_policy}, got {runtime.get('scheduler_policy')}"
            )
        for field in ("prompt_tokens", "output_tokens", "ttft_ms", "elapsed_ms"):
            value = runtime.get(field)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
            ):
                raise RuntimeError(f"invalid runtime field {field}: {value!r}")
        mean_itl_ms = runtime.get("mean_itl_ms")
        if mean_itl_ms is not None and (
            isinstance(mean_itl_ms, bool)
            or not isinstance(mean_itl_ms, (int, float))
            or mean_itl_ms < 0
        ):
            raise RuntimeError(f"invalid runtime field mean_itl_ms: {mean_itl_ms!r}")
        peak_kv_blocks = runtime.get("peak_kv_blocks")
        if peak_kv_blocks is not None and (
            isinstance(peak_kv_blocks, bool)
            or not isinstance(peak_kv_blocks, int)
            or peak_kv_blocks < 0
        ):
            raise RuntimeError(
                f"invalid runtime field peak_kv_blocks: {peak_kv_blocks!r}"
            )

    result_hash = result.get("result_sha256")
    if (
        not isinstance(result_hash, str)
        or len(result_hash) != 64
        or any(character not in string.hexdigits for character in result_hash)
    ):
        raise RuntimeError(f"invalid result SHA-256: {result_hash!r}")

    return {
        "control_plane_reached_completed": True,
        "prediction_count_and_order_matched": True,
        "gpu_runtime_metrics_present": True,
        "scheduler_policy_round_trip_matched": True,
        "result_sha256_present": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Submit one real control-plane -> RabbitMQ -> Worker -> Nano-vLLM GPU "
            "-> callback task and save its evidence."
        )
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--worker-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--model", default="/workspace/models/Qwen3-0.6B")
    parser.add_argument(
        "--scheduler-policy",
        choices=("upstream", "latency", "balanced"),
        default="latency",
    )
    parser.add_argument("--max-tokens", type=int, default=16)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument(
        "--output",
        type=Path,
        default=(
            Path(__file__).resolve().parents[1]
            / "reports"
            / f"gpu-e2e-{datetime.now().date().isoformat()}.json"
        ),
    )
    args = parser.parse_args()

    if args.max_tokens < 1:
        parser.error("--max-tokens must be positive")
    if not 0.0 < args.temperature <= 2.0:
        parser.error("--temperature must be in (0, 2]")

    control_health = wait_until_ready(
        f"{args.base_url}/actuator/health/readiness", args.timeout, "UP"
    )
    worker_health = wait_until_ready(
        f"{args.worker_url}/health/ready", args.timeout, "UP"
    )
    if worker_health.get("backend") != "nano_vllm":
        raise RuntimeError(
            "worker is not configured for the real Nano-vLLM backend: "
            f"{worker_health}"
        )

    items = [
        {
            "item_id": "capital",
            "prompt": "Answer briefly: What is the capital of France?",
            "reference": "Paris",
        },
        {
            "item_id": "arithmetic",
            "prompt": "Answer briefly: What is two plus two?",
            "reference": "4",
        },
    ]
    task_request = {
        "model": {
            "backend": "nano_vllm",
            "model": args.model,
            "scheduler_policy": args.scheduler_policy,
        },
        "generation": {
            "max_tokens": args.max_tokens,
            "temperature": args.temperature,
        },
        "evaluation": {"metrics": ["exact_match", "token_f1"]},
        "items": items,
    }
    idempotency_key = f"gpu-e2e-{uuid4()}"
    submitted_at = utc_now()
    started = time.monotonic()
    submit_status, submission = request_json(
        "POST",
        f"{args.base_url}/api/v1/tasks",
        {
            "X-Api-Key": args.api_key,
            "Idempotency-Key": idempotency_key,
        },
        task_request,
    )
    if submit_status != 202:
        raise RuntimeError(f"task submission returned HTTP {submit_status}: {submission}")
    task_id = str(submission.get("id", ""))
    if not task_id:
        raise RuntimeError(f"task submission returned no ID: {submission}")

    task, observed_states = wait_for_task(
        args.base_url, args.api_key, task_id, args.timeout
    )
    platform_elapsed_ms = (time.monotonic() - started) * 1000.0
    checks = validate_result(
        task,
        [str(item["item_id"]) for item in items],
        args.scheduler_policy,
    )
    checks["worker_reported_nano_vllm_backend"] = True

    report = {
        "schema_version": 1,
        "kind": "real_gpu_platform_end_to_end",
        "recorded_at": utc_now(),
        "scope": (
            "Functional end-to-end evidence only; this single task is not a "
            "scheduler performance comparison or capacity benchmark."
        ),
        "environment": {
            "control_plane_base_url": args.base_url,
            "control_plane_health": control_health,
            "worker_url": args.worker_url,
            "worker_health": worker_health,
            "model": args.model,
        },
        "submission": {
            "submitted_at": submitted_at,
            "http_status": submit_status,
            "idempotency_key": idempotency_key,
            "task_id": task_id,
            "request": task_request,
        },
        "observed_states": observed_states,
        "platform_elapsed_ms": platform_elapsed_ms,
        "checks": checks,
        "task": task,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nSaved report: {args.output.resolve()}")


if __name__ == "__main__":
    main()
