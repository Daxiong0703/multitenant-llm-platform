from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from smoke import request_json


def percentile(values: list[float], percentage: float) -> float:
    if not values:
        raise ValueError("cannot calculate a percentile of an empty sample")
    ordered = sorted(values)
    rank = max(1, math.ceil(percentage / 100.0 * len(ordered)))
    return ordered[rank - 1]


def wait_for_completion(
    base_url: str,
    api_key: str,
    task_id: str,
    timeout: float,
    poll_interval: float,
) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, task = request_json(
            "GET",
            f"{base_url}/api/v1/tasks/{task_id}",
            {"X-Api-Key": api_key},
        )
        status = str(task["status"])
        if status == "COMPLETED":
            return task
        if status == "FAILED":
            raise RuntimeError(f"task {task_id} failed: {task.get('error_message')}")
        time.sleep(poll_interval)
    raise TimeoutError(f"task {task_id} did not complete within {timeout}s")


def run_task(
    index: int,
    base_url: str,
    api_key: str,
    timeout: float,
    poll_interval: float,
) -> dict[str, float | int | str]:
    prompt = f"load-test-item-{index}"
    request_body = {
        "model": {"backend": "mock", "model": "deterministic-echo"},
        "generation": {"max_tokens": 16, "temperature": 0.0},
        "evaluation": {"metrics": ["exact_match"]},
        "items": [
            {
                "item_id": prompt,
                "prompt": prompt,
                "reference": prompt,
            }
        ],
    }
    headers = {
        "X-Api-Key": api_key,
        "Idempotency-Key": f"load-{uuid4()}",
    }
    started = time.perf_counter()
    deadline = time.monotonic() + timeout
    quota_retries = 0
    while True:
        status, submitted = request_json(
            "POST",
            f"{base_url}/api/v1/tasks",
            headers,
            request_body,
            allow_http_error=True,
        )
        if status in {200, 201, 202}:
            break
        if status != 429:
            raise RuntimeError(f"task submission returned HTTP {status}: {submitted}")
        quota_retries += 1
        if time.monotonic() >= deadline:
            raise TimeoutError("timed out waiting for tenant quota admission")
        time.sleep(poll_interval)

    accepted = time.perf_counter()
    task_id = str(submitted["id"])
    task = wait_for_completion(
        base_url,
        api_key,
        task_id,
        timeout,
        poll_interval,
    )
    completed = time.perf_counter()
    metrics = task["result"]["aggregate_metrics"]
    if metrics.get("exact_match") != 1.0:
        raise RuntimeError(f"task {task_id} returned unexpected metrics: {metrics}")
    return {
        "task_id": task_id,
        "submit_ms": (accepted - started) * 1000.0,
        "end_to_end_ms": (completed - started) * 1000.0,
        "quota_429_retries": quota_retries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bounded-concurrency load test for the local deterministic mock stack"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--warmup-requests", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--poll-interval", type=float, default=0.02)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.requests < 1:
        parser.error("--requests must be positive")
    if args.concurrency < 1:
        parser.error("--concurrency must be positive")
    if args.warmup_requests < 0:
        parser.error("--warmup-requests must not be negative")
    if args.timeout <= 0 or args.poll_interval <= 0:
        parser.error("--timeout and --poll-interval must be positive")

    # Warmups initialize HTTP connections, scheduled relays, and application
    # code paths. They are deliberately excluded from the measured sample.
    for warmup in range(args.warmup_requests):
        run_task(
            -(warmup + 1),
            args.base_url,
            args.api_key,
            args.timeout,
            args.poll_interval,
        )

    started = time.perf_counter()
    results: list[dict[str, float | int | str]] = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        futures = [
            executor.submit(
                run_task,
                index,
                args.base_url,
                args.api_key,
                args.timeout,
                args.poll_interval,
            )
            for index in range(args.requests)
        ]
        for future in as_completed(futures):
            results.append(future.result())
    elapsed = time.perf_counter() - started

    submit_ms = [float(result["submit_ms"]) for result in results]
    end_to_end_ms = [float(result["end_to_end_ms"]) for result in results]
    report = {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "scope": (
            "local Docker Compose platform with deterministic mock inference; "
            "not LLM throughput or latency"
        ),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "requests": args.requests,
        "concurrency": args.concurrency,
        "warmup_requests": args.warmup_requests,
        "poll_interval_ms": args.poll_interval * 1000.0,
        "completed": len(results),
        "failures": 0,
        "elapsed_s": elapsed,
        "tasks_per_s": len(results) / elapsed,
        "submit_ms_mean": statistics.fmean(submit_ms),
        "submit_ms_p50": percentile(submit_ms, 50),
        "submit_ms_p95": percentile(submit_ms, 95),
        "end_to_end_ms_mean": statistics.fmean(end_to_end_ms),
        "end_to_end_ms_p50": percentile(end_to_end_ms, 50),
        "end_to_end_ms_p95": percentile(end_to_end_ms, 95),
        "quota_429_retries": sum(
            int(result["quota_429_retries"]) for result in results
        ),
        "task_ids": sorted(str(result["task_id"]) for result in results),
    }
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered, flush=True)


if __name__ == "__main__":
    main()
