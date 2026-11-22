from __future__ import annotations

import threading
from collections import Counter


class WorkerMetrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._outcomes: Counter[str] = Counter()
        self._items = 0
        self._duration_count = 0
        self._duration_sum = 0.0
        self._inflight = 0
        self._consumer_ready = 0

    def started(self) -> None:
        with self._lock:
            self._inflight += 1

    def finished(self, outcome: str, item_count: int, elapsed_s: float) -> None:
        with self._lock:
            self._inflight = max(0, self._inflight - 1)
            self._outcomes[outcome] += 1
            self._items += item_count
            self._duration_count += 1
            self._duration_sum += max(0.0, elapsed_s)

    def set_consumer_ready(self, ready: bool) -> None:
        with self._lock:
            self._consumer_ready = 1 if ready else 0

    def render(self) -> str:
        with self._lock:
            outcomes = dict(self._outcomes)
            items = self._items
            duration_count = self._duration_count
            duration_sum = self._duration_sum
            inflight = self._inflight
            consumer_ready = self._consumer_ready

        lines = [
            "# HELP llm_worker_tasks_total Worker task executions by outcome.",
            "# TYPE llm_worker_tasks_total counter",
        ]
        for outcome, value in sorted(outcomes.items()):
            safe = outcome.replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'llm_worker_tasks_total{{outcome="{safe}"}} {value}')
        lines.extend(
            [
                "# HELP llm_worker_items_total Inference items handled by the worker.",
                "# TYPE llm_worker_items_total counter",
                f"llm_worker_items_total {items}",
                "# HELP llm_worker_task_processing_seconds Worker execution time.",
                "# TYPE llm_worker_task_processing_seconds summary",
                f"llm_worker_task_processing_seconds_count {duration_count}",
                f"llm_worker_task_processing_seconds_sum {duration_sum:.9f}",
                "# HELP llm_worker_tasks_inflight Tasks currently executing in this worker.",
                "# TYPE llm_worker_tasks_inflight gauge",
                f"llm_worker_tasks_inflight {inflight}",
                "# HELP llm_worker_consumer_ready RabbitMQ consumer readiness.",
                "# TYPE llm_worker_consumer_ready gauge",
                f"llm_worker_consumer_ready {consumer_ready}",
            ]
        )
        return "\n".join(lines) + "\n"
