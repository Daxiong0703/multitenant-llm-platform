from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.test_processor import TASK


def settings() -> Settings:
    return Settings(
        service_name="test-worker",
        internal_token="test-secret",
        callback_token="callback-secret",
        control_plane_base_url="http://control-plane:8080",
        rabbitmq_url="amqp://unused",
        rabbitmq_host="unused",
        rabbitmq_port=5672,
        rabbitmq_user="unused",
        rabbitmq_password="unused",
        rabbitmq_vhost="unused",
        task_exchange="tasks",
        task_queue="tasks.v1",
        task_routing_key="task.run",
        retry_exchange="retry",
        retry_queue="retry.v1",
        retry_routing_key="task.retry",
        dead_letter_exchange="dlx",
        dead_letter_queue="dlq.v1",
        dead_routing_key="task.dead",
        retry_limit=3,
        retry_delay_ms=100,
        prefetch_count=1,
        item_concurrency=2,
        consumer_enabled=False,
        model_backend="mock",
        openai_base_url=None,
        openai_api_key=None,
        nano_vllm_base_url=None,
        nano_vllm_api_key=None,
    )


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app(settings()))

    def test_health_does_not_require_token(self) -> None:
        response = self.client.get("/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["service"], "test-worker")

    def test_run_once_rejects_missing_or_wrong_token(self) -> None:
        self.assertEqual(
            self.client.post("/internal/v1/run-once", json=TASK).status_code,
            422,
        )
        response = self.client.post(
            "/internal/v1/run-once",
            json=TASK,
            headers={"X-Internal-Token": "wrong"},
        )
        self.assertEqual(response.status_code, 401)

    def test_run_once_returns_tenant_scoped_result(self) -> None:
        response = self.client.post(
            "/internal/v1/run-once",
            json=TASK,
            headers={"X-Internal-Token": "test-secret"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["tenant_id"], TASK["tenant_id"])
        self.assertEqual(payload["task_id"], TASK["task_id"])
        self.assertEqual(payload["aggregate_metrics"]["exact_match"], 0.5)

        metrics = self.client.get("/metrics")
        self.assertEqual(metrics.status_code, 200)
        self.assertIn(
            'llm_worker_tasks_total{outcome="run_once_completed"} 1',
            metrics.text,
        )
        self.assertIn("llm_worker_tasks_inflight 0", metrics.text)


if __name__ == "__main__":
    unittest.main()
