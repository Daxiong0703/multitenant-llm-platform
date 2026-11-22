from __future__ import annotations

import json
import time
from typing import Any

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, IncomingMessage, Message
from pydantic import ValidationError

from .callback import ControlPlaneResultSink
from .config import Settings
from .contracts import TaskEnvelope
from .processor import PermanentTaskError, TaskProcessor
from .telemetry import WorkerMetrics


class RabbitTaskConsumer:
    def __init__(
        self,
        settings: Settings,
        processor: TaskProcessor,
        metrics: WorkerMetrics | None = None,
    ):
        self._settings = settings
        self._processor = processor
        self._sink = ControlPlaneResultSink(
            settings.control_plane_base_url,
            settings.callback_token,
        )
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._retry_exchange: aio_pika.abc.AbstractExchange | None = None
        self._dead_exchange: aio_pika.abc.AbstractExchange | None = None
        self._metrics = metrics or WorkerMetrics()
        self.ready = False

    async def start(self) -> None:
        if self._settings.rabbitmq_url:
            self._connection = await aio_pika.connect_robust(
                self._settings.rabbitmq_url
            )
        else:
            self._connection = await aio_pika.connect_robust(
                host=self._settings.rabbitmq_host,
                port=self._settings.rabbitmq_port,
                login=self._settings.rabbitmq_user,
                password=self._settings.rabbitmq_password,
                virtualhost=self._settings.rabbitmq_vhost,
            )
        self._channel = await self._connection.channel(publisher_confirms=True)
        await self._channel.set_qos(prefetch_count=self._settings.prefetch_count)

        task_exchange = await self._channel.declare_exchange(
            self._settings.task_exchange,
            ExchangeType.DIRECT,
            durable=True,
        )
        self._retry_exchange = await self._channel.declare_exchange(
            self._settings.retry_exchange,
            ExchangeType.DIRECT,
            durable=True,
        )
        self._dead_exchange = await self._channel.declare_exchange(
            self._settings.dead_letter_exchange,
            ExchangeType.DIRECT,
            durable=True,
        )

        task_queue = await self._channel.declare_queue(
            self._settings.task_queue,
            durable=True,
        )
        retry_queue = await self._channel.declare_queue(
            self._settings.retry_queue,
            durable=True,
            arguments={
                "x-message-ttl": self._settings.retry_delay_ms,
                "x-dead-letter-exchange": self._settings.task_exchange,
                "x-dead-letter-routing-key": self._settings.task_routing_key,
            },
        )
        dead_queue = await self._channel.declare_queue(
            self._settings.dead_letter_queue,
            durable=True,
        )
        await task_queue.bind(
            task_exchange,
            routing_key=self._settings.task_routing_key,
        )
        await retry_queue.bind(
            self._retry_exchange,
            routing_key=self._settings.retry_routing_key,
        )
        await dead_queue.bind(
            self._dead_exchange,
            routing_key=self._settings.dead_routing_key,
        )
        await task_queue.consume(self._handle, no_ack=False)
        self.ready = True
        self._metrics.set_consumer_ready(True)

    async def close(self) -> None:
        self.ready = False
        self._metrics.set_consumer_ready(False)
        if self._channel is not None and not self._channel.is_closed:
            await self._channel.close()
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()

    async def _handle(self, message: IncomingMessage) -> None:
        started = time.perf_counter()
        item_count = 0
        outcome = "handler_error"
        self._metrics.started()
        try:
            try:
                payload = json.loads(message.body)
                task = TaskEnvelope.model_validate(payload)
                item_count = len(task.items)
            except (json.JSONDecodeError, ValidationError, UnicodeDecodeError) as exc:
                await self._publish_dead(message, f"invalid task envelope: {exc}")
                await message.ack()
                outcome = "dead_invalid"
                return

            try:
                result = await self._processor.process(task)
                await self._sink.send(task, result)
            except PermanentTaskError as exc:
                await self._publish_dead(message, f"permanent task error: {exc}")
                await message.ack()
                outcome = "dead_permanent"
            except Exception as exc:  # transient model, network, or callback failure
                retries = self._retry_count(message)
                if retries >= self._settings.retry_limit:
                    await self._publish_dead(message, f"retry limit reached: {exc}")
                    outcome = "dead_retry_exhausted"
                else:
                    await self._publish_retry(message, retries + 1, str(exc))
                    outcome = "retry"
                await message.ack()
            else:
                # The callback has committed the idempotent result before ack.
                await message.ack()
                outcome = "completed"
        finally:
            self._metrics.finished(
                outcome,
                item_count,
                time.perf_counter() - started,
            )

    @staticmethod
    def _retry_count(message: IncomingMessage) -> int:
        headers: dict[str, Any] = dict(message.headers or {})
        try:
            return int(headers.get("x-retry-count", 0))
        except (TypeError, ValueError):
            return 0

    async def _publish_retry(
        self,
        original: IncomingMessage,
        retry_count: int,
        error: str,
    ) -> None:
        if self._retry_exchange is None:
            raise RuntimeError("retry exchange is not initialized")
        headers = dict(original.headers or {})
        headers.update(
            {
                "x-retry-count": retry_count,
                "x-last-error": error[:500],
            }
        )
        await self._retry_exchange.publish(
            Message(
                body=original.body,
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                headers=headers,
                correlation_id=original.correlation_id,
                message_id=original.message_id,
            ),
            routing_key=self._settings.retry_routing_key,
            mandatory=True,
        )

    async def _publish_dead(self, original: IncomingMessage, error: str) -> None:
        if self._dead_exchange is None:
            raise RuntimeError("dead-letter exchange is not initialized")
        headers = dict(original.headers or {})
        headers["x-dead-reason"] = error[:500]
        await self._dead_exchange.publish(
            Message(
                body=original.body,
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                headers=headers,
                correlation_id=original.correlation_id,
                message_id=original.message_id,
            ),
            routing_key=self._settings.dead_routing_key,
            mandatory=True,
        )
