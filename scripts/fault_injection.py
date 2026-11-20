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


def start_service_without_dependencies(service: str) -> None:
    container_id = compose("ps", "--all", "-q", service, capture=True).strip()
    if not container_id:
        raise RuntimeError(f"Compose container for {service!r} does not exist")
    subprocess.run(["docker", "start", container_id], check=True)


def queue_depth(vhost: str, queue: str) -> int:
    output = compose(
        "exec",
        "-T",
        "rabbitmq",
        "rabbitmqctl",
        "-t",
        "20",
        "list_queues",
        "-p",
        vhost,
        "name",
        "messages",
        capture=True,
    )
    for line in output.splitlines():
        columns = line.split()
        if len(columns) == 2 and columns[0] == queue:
            return int(columns[1])
    raise RuntimeError(f"queue {queue!r} was not reported by RabbitMQ")


def wait_for_readiness(base_url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, payload = request_json(
                "GET",
                f"{base_url}/actuator/health/readiness",
            )
            if status == 200 and payload.get("status") == "UP":
                return
        except (OSError, RuntimeError, TimeoutError):
            pass
        time.sleep(0.5)
    raise TimeoutError("control plane did not become ready after restart")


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
            raise RuntimeError(
                f"task reached {status} before fault injection; worker may still be running"
            )
        time.sleep(0.25)
    raise TimeoutError("task was not dispatched before control-plane shutdown")


def wait_for_queue_message(
    vhost: str,
    queue: str,
    timeout: float,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if queue_depth(vhost, queue) > 0:
            return True
        time.sleep(0.25)
    return False


def main() -> None:
    default_port = local_setting("CONTROL_PLANE_PORT", "18080")
    parser = argparse.ArgumentParser(
        description="Inject a control-plane outage and verify RabbitMQ retry recovery"
    )
    parser.add_argument("--base-url", default=f"http://127.0.0.1:{default_port}")
    parser.add_argument("--api-key", default="dev-tenant-key")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    vhost = local_setting("RABBITMQ_VHOST", "llm")
    retry_queue = local_setting("RETRY_QUEUE", "llm.tasks.retry.v1")
    task_request = {
        "model": {"backend": "mock", "model": "deterministic-echo"},
        "generation": {"max_tokens": 16, "temperature": 0.0},
        "evaluation": {"metrics": ["exact_match"]},
        "items": [
            {
                "item_id": "retry-recovery",
                "prompt": "retry recovery",
                "reference": "retry recovery",
            }
        ],
    }
    task_id: str | None = None
    started = time.monotonic()
    try:
        compose("stop", "worker")
        _, submitted = request_json(
            "POST",
            f"{args.base_url}/api/v1/tasks",
            {
                "X-Api-Key": args.api_key,
                "Idempotency-Key": f"fault-retry-{uuid4()}",
            },
            task_request,
        )
        task_id = str(submitted["id"])
        wait_for_dispatched(args.base_url, args.api_key, task_id, args.timeout)

        compose("stop", "control-plane")
        # `docker compose start worker` may also start its dependencies. Start
        # the existing container directly so the control plane stays down and
        # the callback failure is deterministic.
        start_service_without_dependencies("worker")
        retry_seen = wait_for_queue_message(vhost, retry_queue, 20.0)
        if not retry_seen:
            raise RuntimeError("task did not enter the RabbitMQ retry queue")

        compose("start", "control-plane")
        wait_for_readiness(args.base_url, args.timeout)
        task = wait_for_task(
            args.base_url,
            args.api_key,
            task_id,
            "COMPLETED",
            args.timeout,
        )
        if task["result"]["aggregate_metrics"]["exact_match"] != 1.0:
            raise RuntimeError(f"unexpected recovered task result: {task['result']}")
        retry_drained = queue_depth(vhost, retry_queue) == 0
        if not retry_drained:
            raise RuntimeError("retry queue did not drain after task recovery")

        print(
            json.dumps(
                {
                    "checks": {
                        "message_entered_retry_queue": True,
                        "task_completed_after_control_plane_restart": True,
                        "retry_queue_drained": True,
                    },
                    "task_id": task_id,
                    "elapsed_s": time.monotonic() - started,
                },
                indent=2,
            ),
            flush=True,
        )
    finally:
        # Restore the development stack even when an assertion fails.
        compose("start", "control-plane", "worker")


if __name__ == "__main__":
    main()
