from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.consumer import RabbitTaskConsumer
from app.processor import PermanentTaskError
from tests.test_api import settings
from tests.test_processor import TASK


def incoming_message(*, body: bytes | None = None, retry_count: int = 0):
    return SimpleNamespace(
        body=body if body is not None else json.dumps(TASK).encode("utf-8"),
        headers={"x-retry-count": retry_count} if retry_count else {},
        correlation_id="correlation-1",
        message_id="message-1",
        ack=AsyncMock(),
    )


class ConsumerRoutingTests(unittest.TestCase):
    def make_consumer(self, processor: AsyncMock) -> RabbitTaskConsumer:
        consumer = RabbitTaskConsumer(settings(), processor)
        consumer._retry_exchange = AsyncMock()
        consumer._dead_exchange = AsyncMock()
        return consumer

    def test_permanent_task_error_is_dead_lettered_without_retry(self) -> None:
        processor = AsyncMock()
        processor.process.side_effect = PermanentTaskError("unsupported backend")
        consumer = self.make_consumer(processor)
        message = incoming_message()

        asyncio.run(consumer._handle(message))

        consumer._retry_exchange.publish.assert_not_awaited()
        consumer._dead_exchange.publish.assert_awaited_once()
        published = consumer._dead_exchange.publish.await_args.args[0]
        self.assertIn("permanent task error", published.headers["x-dead-reason"])
        message.ack.assert_awaited_once()
        self.assertIn(
            'llm_worker_tasks_total{outcome="dead_permanent"} 1',
            consumer._metrics.render(),
        )

    def test_transient_error_is_published_to_retry_queue(self) -> None:
        processor = AsyncMock()
        processor.process.side_effect = RuntimeError("provider unavailable")
        consumer = self.make_consumer(processor)
        message = incoming_message(retry_count=1)

        asyncio.run(consumer._handle(message))

        consumer._dead_exchange.publish.assert_not_awaited()
        consumer._retry_exchange.publish.assert_awaited_once()
        published = consumer._retry_exchange.publish.await_args.args[0]
        self.assertEqual(2, published.headers["x-retry-count"])
        self.assertEqual("provider unavailable", published.headers["x-last-error"])
        message.ack.assert_awaited_once()

    def test_retry_limit_and_malformed_payload_go_to_dead_letter_queue(self) -> None:
        processor = AsyncMock()
        processor.process.side_effect = RuntimeError("still unavailable")
        consumer = self.make_consumer(processor)
        exhausted = incoming_message(retry_count=settings().retry_limit)

        asyncio.run(consumer._handle(exhausted))

        consumer._dead_exchange.publish.assert_awaited_once()
        consumer._retry_exchange.publish.assert_not_awaited()
        exhausted.ack.assert_awaited_once()

        processor.reset_mock()
        consumer._dead_exchange.reset_mock()
        malformed = incoming_message(body=b"not-json")

        asyncio.run(consumer._handle(malformed))

        processor.process.assert_not_awaited()
        consumer._dead_exchange.publish.assert_awaited_once()
        malformed.ack.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
