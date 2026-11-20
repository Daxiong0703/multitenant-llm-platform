package com.example.llmplatform.task;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;

import com.example.llmplatform.task.TaskContracts.CallbackMessage;
import com.example.llmplatform.task.TaskContracts.EvaluationRequest;
import com.example.llmplatform.task.TaskContracts.GenerationRequest;
import com.example.llmplatform.task.TaskContracts.InferenceItemRequest;
import com.example.llmplatform.task.TaskContracts.ModelRequest;
import com.example.llmplatform.task.TaskContracts.TaskEnvelopeMessage;
import org.junit.jupiter.api.Test;
import org.springframework.amqp.core.Message;
import org.springframework.amqp.core.MessageBuilder;
import tools.jackson.databind.json.JsonMapper;

class DeadLetterConsumerTest {
    private final JsonMapper json = mock(JsonMapper.class);
    private final WorkerFailureService failures = mock(WorkerFailureService.class);
    private final DeadLetterConsumer consumer = new DeadLetterConsumer(json, failures);

    @Test
    void validDeadLetterMarksTheMatchingAttemptFailed() throws Exception {
        TaskEnvelopeMessage envelope = new TaskEnvelopeMessage(
                1,
                "event-1",
                "task-1",
                "attempt-1",
                "tenant-1",
                Instant.parse("2026-11-18T00:00:00Z"),
                new ModelRequest("openai_compatible", "model"),
                new GenerationRequest(16, 0.0),
                new EvaluationRequest(List.of("exact_match")),
                List.of(new InferenceItemRequest("item-1", "prompt", "answer")),
                new CallbackMessage("/internal/v1/attempts/results")
        );
        byte[] body = "{}".getBytes(StandardCharsets.UTF_8);
        when(json.readValue(body, TaskEnvelopeMessage.class)).thenReturn(envelope);
        Message message = MessageBuilder.withBody(body)
                .setHeader("x-dead-reason", "unsupported backend")
                .build();

        consumer.handle(message);

        verify(failures).fail(
                "task-1",
                "attempt-1",
                "tenant-1",
                "unsupported backend"
        );
    }

    @Test
    void malformedDeadLetterIsAcknowledgedWithoutChangingATask() throws Exception {
        byte[] body = "not-json".getBytes(StandardCharsets.UTF_8);
        when(json.readValue(body, TaskEnvelopeMessage.class))
                .thenThrow(new IllegalArgumentException("invalid JSON"));

        consumer.handle(new Message(body));

        verify(failures, never()).fail(any(), any(), any(), any());
    }

    @Test
    void failureMessagesAreBoundedForDatabaseStorage() {
        String oversized = "x".repeat(1200);

        String safe = WorkerFailureService.safeMessage(oversized);

        org.junit.jupiter.api.Assertions.assertEquals(1000, safe.length());
        org.junit.jupiter.api.Assertions.assertEquals(
                "task moved to the dead-letter queue",
                WorkerFailureService.safeMessage(" ")
        );
    }
}
