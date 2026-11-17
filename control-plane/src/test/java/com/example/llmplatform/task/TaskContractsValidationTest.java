package com.example.llmplatform.task;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.Instant;
import java.util.List;
import java.util.Map;

import jakarta.validation.Validation;
import jakarta.validation.Validator;
import org.junit.jupiter.api.Test;

class TaskContractsValidationTest {
    private final Validator validator = Validation.buildDefaultValidatorFactory()
            .getValidator();

    @Test
    void validCreateRequestPassesBeanValidation() {
        TaskContracts.CreateTaskRequest request = new TaskContracts.CreateTaskRequest(
                new TaskContracts.ModelRequest("mock", "deterministic-echo"),
                new TaskContracts.GenerationRequest(32, 0.0),
                new TaskContracts.EvaluationRequest(
                        List.of("exact_match", "token_f1")
                ),
                List.of(new TaskContracts.InferenceItemRequest(
                        "item-1",
                        "hello",
                        "hello"
                ))
        );

        assertTrue(validator.validate(request).isEmpty());
    }

    @Test
    void invalidBackendAndGenerationLimitsAreRejected() {
        TaskContracts.CreateTaskRequest request = new TaskContracts.CreateTaskRequest(
                new TaskContracts.ModelRequest("arbitrary", "model"),
                new TaskContracts.GenerationRequest(0, 3.0),
                new TaskContracts.EvaluationRequest(List.of("exact_match")),
                List.of(new TaskContracts.InferenceItemRequest(
                        "item-1",
                        "hello",
                        "hello"
                ))
        );

        assertFalse(validator.validate(request).isEmpty());
    }

    @Test
    void malformedWorkerResultIsRejectedAtTheApiBoundary() {
        Instant now = Instant.parse("2026-11-17T00:00:00Z");
        TaskContracts.TaskResultRequest result = new TaskContracts.TaskResultRequest(
                2,
                "event",
                "task",
                "attempt",
                "tenant",
                "FAILED",
                now,
                now,
                List.of(new TaskContracts.PredictionResult(
                        "item-1",
                        "answer",
                        Map.of("exact_match", 2.0)
                )),
                Map.of("unexpected", Double.NaN),
                "short"
        );

        assertFalse(validator.validate(result).isEmpty());
    }
}
