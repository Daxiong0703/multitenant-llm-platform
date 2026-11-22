from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from load_test import percentile, run_task
from smoke import request_json


def check_health(base_url: str, worker_url: str) -> None:
    _, control = request_json("GET", f"{base_url}/actuator/health/readiness")
    _, worker = request_json("GET", f"{worker_url}/health/ready")
    if control.get("status") != "UP" or worker.get("status") != "UP":
        raise RuntimeError(f"unhealthy services: control={control}, worker={worker}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rate-limited stability test for the local deterministic mock stack"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--worker-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--duration", type=float, default=1800.0)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--round-interval", type=float, default=5.0)
    parser.add_argument("--poll-interval", type=float, default=0.02)
    parser.add_argument("--task-timeout", type=float, default=120.0)
    parser.add_argument("--health-interval", type=float, default=15.0)
    parser.add_argument("--progress-interval", type=float, default=60.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.duration <= 0 or args.round_interval <= 0:
        parser.error("--duration and --round-interval must be positive")
    if args.concurrency < 1:
        parser.error("--concurrency must be positive")

    started = time.monotonic()
    deadline = started + args.duration
    next_health = started
    next_progress = started + args.progress_interval
    results: list[dict[str, float | int | str]] = []
    errors: list[str] = []
    health_checks = 0
    task_index = 0

    try:
        with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
            while time.monotonic() < deadline:
                round_started = time.monotonic()
                if round_started >= next_health:
                    check_health(args.base_url, args.worker_url)
                    health_checks += 1
                    next_health = round_started + args.health_interval

                futures = [
                    executor.submit(
                        run_task,
                        task_index + offset,
                        args.base_url,
                        args.api_key,
                        args.task_timeout,
                        args.poll_interval,
                    )
                    for offset in range(args.concurrency)
                ]
                task_index += args.concurrency
                for future in as_completed(futures):
                    results.append(future.result())

                now = time.monotonic()
                if now >= next_progress:
                    print(
                        json.dumps(
                            {
                                "elapsed_s": now - started,
                                "completed": len(results),
                                "health_checks": health_checks,
                            }
                        ),
                        flush=True,
                    )
                    next_progress = now + args.progress_interval
                remaining = args.round_interval - (time.monotonic() - round_started)
                if remaining > 0:
                    time.sleep(min(remaining, max(0.0, deadline - time.monotonic())))
    except Exception as exception:  # report partial evidence before failing
        errors.append(f"{type(exception).__name__}: {exception}")

    elapsed = time.monotonic() - started
    end_to_end = [float(result["end_to_end_ms"]) for result in results]
    submit = [float(result["submit_ms"]) for result in results]
    report: dict[str, object] = {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "scope": (
            "local Docker Compose platform with deterministic mock inference; "
            "rate-limited stability evidence, not LLM performance"
        ),
        "target_duration_s": args.duration,
        "elapsed_s": elapsed,
        "concurrency": args.concurrency,
        "round_interval_s": args.round_interval,
        "completed": len(results),
        "failures": len(errors),
        "errors": errors,
        "health_checks": health_checks,
        "quota_429_retries": sum(
            int(result["quota_429_retries"]) for result in results
        ),
        "task_id_samples": [
            str(result["task_id"])
            for result in (results[:5] + results[-5:])
        ],
    }
    if results:
        report.update(
            {
                "tasks_per_s": len(results) / elapsed,
                "submit_ms_mean": statistics.fmean(submit),
                "submit_ms_p50": percentile(submit, 50),
                "submit_ms_p95": percentile(submit, 95),
                "end_to_end_ms_mean": statistics.fmean(end_to_end),
                "end_to_end_ms_p50": percentile(end_to_end, 50),
                "end_to_end_ms_p95": percentile(end_to_end, 95),
                "end_to_end_ms_p99": percentile(end_to_end, 99),
                "end_to_end_ms_max": max(end_to_end),
            }
        )
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered, flush=True)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
