package com.example.llmplatform.task;

import com.example.llmplatform.task.TaskContracts.TaskEnvelopeMessage;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.core.Message;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.json.JsonMapper;

@Component
public class DeadLetterConsumer {
    private static final Logger log = LoggerFactory.getLogger(DeadLetterConsumer.class);
    private static final String DEAD_REASON_HEADER = "x-dead-reason";

    private final JsonMapper json;
    private final WorkerFailureService failures;

    public DeadLetterConsumer(JsonMapper json, WorkerFailureService failures) {
        this.json = json;
        this.failures = failures;
    }

    @RabbitListener(queues = "${platform.dead-letter-queue}")
    public void handle(Message message) {
        TaskEnvelopeMessage envelope;
        try {
            envelope = json.readValue(message.getBody(), TaskEnvelopeMessage.class);
        } catch (Exception exception) {
            // A poison message without a trustworthy task identity cannot be
            // reconciled. Returning acknowledges it instead of hot-looping.
            log.error(
                    "Discarding malformed dead letter {}: {}",
                    message.getMessageProperties().getMessageId(),
                    exception.getMessage()
            );
            return;
        }
        Object header = message.getMessageProperties().getHeaders().get(DEAD_REASON_HEADER);
        String reason = header == null
                ? "task moved to the dead-letter queue"
                : header.toString();
        failures.fail(
                envelope.taskId(),
                envelope.attemptId(),
                envelope.tenantId(),
                reason
        );
    }
}
