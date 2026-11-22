package com.example.llmplatform.task;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.util.List;

import com.example.llmplatform.api.ApiException;
import com.example.llmplatform.tenant.TenantPrincipal;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;

class TaskServiceValidationTest {
    private static final TenantPrincipal TENANT = new TenantPrincipal(
            "00000000-0000-0000-0000-000000000001",
            "test",
            2
    );

    private final TaskService service = new TaskService(null, null, null, null);

    @Test
    void schedulerPolicyIsRejectedForNonNanoBackendBeforePersistence() {
        ApiException error = assertThrows(
                ApiException.class,
                () -> service.create(
                        TENANT,
                        "invalid-policy",
                        request("mock", "balanced", 0.0)
                )
        );

        assertEquals(HttpStatus.BAD_REQUEST, error.status());
        assertEquals(
                "scheduler_policy is only configurable for nano_vllm",
                error.getMessage()
        );
    }

    @Test
    void zeroTemperatureIsRejectedForNanoVllmBeforePersistence() {
        ApiException error = assertThrows(
                ApiException.class,
                () -> service.create(
                        TENANT,
                        "invalid-temperature",
                        request("nano_vllm", "latency", 0.0)
                )
        );

        assertEquals(HttpStatus.BAD_REQUEST, error.status());
        assertEquals(
                "nano_vllm requires temperature greater than 1e-10",
                error.getMessage()
        );
    }

    private TaskContracts.CreateTaskRequest request(
            String backend,
            String schedulerPolicy,
            double temperature
    ) {
        return new TaskContracts.CreateTaskRequest(
                new TaskContracts.ModelRequest(backend, "model", schedulerPolicy),
                new TaskContracts.GenerationRequest(32, temperature),
                new TaskContracts.EvaluationRequest(List.of("exact_match")),
                List.of(new TaskContracts.InferenceItemRequest("item-1", "hello", "hello"))
        );
    }
}
