package com.example.llmplatform.task;

import java.time.Instant;
import java.util.List;
import java.util.Map;

import jakarta.validation.Valid;
import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import tools.jackson.databind.JsonNode;

public final class TaskContracts {
    private TaskContracts() {
    }

    public record InferenceItemRequest(
            @NotBlank @Size(max = 128) String itemId,
            @NotBlank @Size(max = 32768) String prompt,
            @Size(max = 32768) String reference
    ) {
    }

    public record ModelRequest(
            @NotBlank
            @Pattern(regexp = "mock|openai_compatible|nano_vllm")
            String backend,
            @NotBlank @Size(max = 255) String model,
            @NotBlank
            @Pattern(regexp = "upstream|latency|balanced")
            String schedulerPolicy
    ) {
        public ModelRequest {
            if (schedulerPolicy == null || schedulerPolicy.isBlank()) {
                schedulerPolicy = "upstream";
            }
        }

        public ModelRequest(String backend, String model) {
            this(backend, model, "upstream");
        }
    }

    public record GenerationRequest(
            @Min(1) @Max(4096) int maxTokens,
            @DecimalMin("0.0") @DecimalMax("2.0") double temperature
    ) {
    }

    public record EvaluationRequest(
            @NotEmpty @Size(max = 2)
            List<@Pattern(regexp = "exact_match|token_f1") String> metrics
    ) {
    }

    public record CreateTaskRequest(
            @NotNull @Valid ModelRequest model,
            @NotNull @Valid GenerationRequest generation,
            @NotNull @Valid EvaluationRequest evaluation,
            @NotEmpty @Size(max = 100) List<@Valid InferenceItemRequest> items
    ) {
    }

    public record CallbackMessage(String path) {
    }

    public record TaskEnvelopeMessage(
            int schemaVersion,
            String eventId,
            String taskId,
            String attemptId,
            String tenantId,
            Instant createdAt,
            ModelRequest model,
            GenerationRequest generation,
            EvaluationRequest evaluation,
            List<InferenceItemRequest> items,
            CallbackMessage callback
    ) {
    }

    public record InferenceRuntime(
            @NotBlank
            @Pattern(regexp = "upstream|latency|balanced")
            String schedulerPolicy,
            @Min(0) int promptTokens,
            @Min(0) int outputTokens,
            @DecimalMin("0.0") double ttftMs,
            @DecimalMin("0.0") Double meanItlMs,
            @DecimalMin("0.0") double elapsedMs,
            @Min(0) Integer peakKvBlocks
    ) {
    }

    public record PredictionResult(
            @NotBlank @Size(max = 128) String itemId,
            @NotNull String text,
            @NotNull @Size(max = 2)
            Map<@Pattern(regexp = "exact_match|token_f1") String,
                    @NotNull @DecimalMin("0.0") @DecimalMax("1.0") Double> metrics,
            @Valid InferenceRuntime runtime
    ) {
        public PredictionResult(String itemId, String text, Map<String, Double> metrics) {
            this(itemId, text, metrics, null);
        }
    }

    public record TaskResultRequest(
            @Min(1) @Max(1) int schemaVersion,
            @NotBlank String eventId,
            @NotBlank String taskId,
            @NotBlank String attemptId,
            @NotBlank String tenantId,
            @NotBlank @Pattern(regexp = "COMPLETED") String status,
            @NotNull Instant startedAt,
            @NotNull Instant finishedAt,
            @NotEmpty @Size(max = 100) List<@Valid PredictionResult> predictions,
            @NotNull @Size(max = 2)
            Map<@Pattern(regexp = "exact_match|token_f1") String,
                    @NotNull @DecimalMin("0.0") @DecimalMax("1.0") Double> aggregateMetrics,
            @NotBlank @Pattern(regexp = "[0-9a-f]{64}") String resultSha256
    ) {
    }

    public record TaskView(
            String id,
            String tenantId,
            String status,
            String modelBackend,
            String modelName,
            String currentAttemptId,
            JsonNode request,
            JsonNode result,
            String resultSha256,
            String errorMessage,
            Instant createdAt,
            Instant updatedAt,
            Instant completedAt
    ) {
    }

    public record TaskSummary(
            String id,
            String status,
            String modelBackend,
            String modelName,
            String errorMessage,
            Instant createdAt,
            Instant updatedAt,
            Instant completedAt
    ) {
    }

    public record TaskPage(
            List<TaskSummary> items,
            int page,
            int size,
            long total
    ) {
    }
}
