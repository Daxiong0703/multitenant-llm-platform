from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SCRIPTS = PROJECT / "scripts"


def run(*arguments: str) -> None:
    subprocess.run(arguments, cwd=PROJECT, check=True)


def wait_for_endpoint(url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except (OSError, RuntimeError, TimeoutError):
            pass
        time.sleep(0.5)
    raise TimeoutError(f"endpoint did not become ready: {url}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build, start, verify, and summarize the local demonstration stack"
    )
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Also run outage recovery, quota reconciliation, and a 20-task load check",
    )
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()

    compose = ["docker", "compose", "up", "-d"]
    if not args.skip_build:
        compose.append("--build")
    run(*compose)

    wait_for_endpoint(
        "http://127.0.0.1:18080/actuator/health/readiness",
        args.timeout,
    )
    wait_for_endpoint("http://127.0.0.1:8000/health/ready", args.timeout)
    wait_for_endpoint("http://127.0.0.1:9090/-/ready", args.timeout)
    wait_for_endpoint("http://127.0.0.1:3000/api/health", args.timeout)

    run(
        sys.executable,
        str(SCRIPTS / "smoke.py"),
        "--timeout",
        str(args.timeout),
    )
    if args.full:
        run(
            sys.executable,
            str(SCRIPTS / "fault_injection.py"),
            "--timeout",
            str(args.timeout),
        )
        run(
            sys.executable,
            str(SCRIPTS / "reconciliation_check.py"),
            "--timeout",
            str(args.timeout),
        )
        run(
            sys.executable,
            str(SCRIPTS / "load_test.py"),
            "--requests",
            "20",
            "--concurrency",
            "2",
        )

    print(
        json.dumps(
            {
                "status": "READY",
                "mode": "full" if args.full else "quick",
                "links": {
                    "grafana": "http://127.0.0.1:3000/d/llm-platform",
                    "prometheus": "http://127.0.0.1:9090",
                    "control_plane": "http://127.0.0.1:18080",
                    "worker_docs": "http://127.0.0.1:8000/docs",
                    "rabbitmq": "http://127.0.0.1:15672",
                },
            },
            indent=2,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
