package com.example.llmplatform.outbox;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import com.example.llmplatform.config.PlatformProperties;
import org.springframework.amqp.core.Message;
import org.springframework.amqp.core.MessageBuilder;
import org.springframework.amqp.core.MessageProperties;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class OutboxRelay {
    private final JdbcTemplate jdbc;
    private final RabbitTemplate rabbit;
    private final PlatformProperties properties;
    private final AtomicBoolean running = new AtomicBoolean();

    public OutboxRelay(
            JdbcTemplate jdbc,
            RabbitTemplate rabbit,
            PlatformProperties properties
    ) {
        this.jdbc = jdbc;
        this.rabbit = rabbit;
        this.properties = properties;
    }

    @Scheduled(fixedDelayString = "${platform.outbox-delay-ms:500}")
    public void publishBatch() {
        if (!running.compareAndSet(false, true)) {
            return;
        }
        try {
            for (OutboxRow row : loadPending()) {
                publish(row);
            }
        } finally {
            running.set(false);
        }
    }

    private List<OutboxRow> loadPending() {
        return jdbc.query(
                """
                SELECT id, aggregate_id, payload_json
                FROM outbox_events
                WHERE published_at IS NULL
                ORDER BY created_at
                LIMIT 50
                """,
                (resultSet, rowNum) -> new OutboxRow(
                        resultSet.getString("id"),
                        resultSet.getString("aggregate_id"),
                        resultSet.getString("payload_json")
                )
        );
    }

    private void publish(OutboxRow row) {
        try {
            CorrelationData correlation = new CorrelationData(row.eventId());
            Message message = MessageBuilder
                    .withBody(row.payloadJson().getBytes(StandardCharsets.UTF_8))
                    .setContentType(MessageProperties.CONTENT_TYPE_JSON)
                    .setMessageId(row.eventId())
                    .setCorrelationId(row.taskId())
                    .setDeliveryMode(org.springframework.amqp.core.MessageDeliveryMode.PERSISTENT)
                    .build();
            rabbit.send(
                    properties.taskExchange(),
                    properties.taskRoutingKey(),
                    message,
                    correlation
            );
            CorrelationData.Confirm confirm = correlation.getFuture().get(10, TimeUnit.SECONDS);
            if (!confirm.ack() || correlation.getReturned() != null) {
                throw new IllegalStateException(
                        confirm.reason() == null ? "message was returned or nacked" : confirm.reason()
                );
            }
            jdbc.update(
                    """
                    UPDATE outbox_events
                    SET published_at = CURRENT_TIMESTAMP(6),
                        publish_attempts = publish_attempts + 1,
                        last_error = NULL
                    WHERE id = ? AND published_at IS NULL
                    """,
                    row.eventId()
            );
            jdbc.update(
                    """
                    UPDATE inference_tasks
                    SET status = 'DISPATCHED', version = version + 1
                    WHERE id = ? AND status = 'QUEUED'
                    """,
                    row.taskId()
            );
            jdbc.update(
                    """
                    UPDATE task_attempts SET status = 'DISPATCHED'
                    WHERE task_id = ? AND status = 'QUEUED'
                    """,
                    row.taskId()
            );
        } catch (Exception exception) {
            jdbc.update(
                    """
                    UPDATE outbox_events
                    SET publish_attempts = publish_attempts + 1, last_error = ?
                    WHERE id = ? AND published_at IS NULL
                    """,
                    safeMessage(exception),
                    row.eventId()
            );
        }
    }

    private String safeMessage(Exception exception) {
        String value = exception.getClass().getSimpleName() + ": " + exception.getMessage();
        return value.length() <= 1000 ? value : value.substring(0, 1000);
    }

    private record OutboxRow(String eventId, String taskId, String payloadJson) {
    }
}
