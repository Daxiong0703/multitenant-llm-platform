package com.example.llmplatform.task;

import static com.example.llmplatform.task.TaskContracts.TaskResultRequest;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.Instant;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.example.llmplatform.api.ApiException;
import com.example.llmplatform.observability.PlatformMetrics;
import com.example.llmplatform.quota.QuotaService;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import tools.jackson.databind.json.JsonMapper;

@Service
public class WorkerResultService {
    private final JdbcTemplate jdbc;
    private final JsonMapper json;
    private final QuotaService quota;
    private final PlatformMetrics metrics;

    public WorkerResultService(
            JdbcTemplate jdbc,
            JsonMapper json,
            QuotaService quota,
            PlatformMetrics metrics
    ) {
        this.jdbc = jdbc;
        this.json = json;
        this.quota = quota;
        this.metrics = metrics;
    }

    @Transactional
    public void complete(TaskResultRequest result) {
        TaskState task = jdbc.query(
                """
                SELECT tenant_id, current_attempt_id, status, result_sha256,
                       request_json, created_at
                FROM inference_tasks
                WHERE id = ? AND tenant_id = ?
                FOR UPDATE
                """,
                resultSet -> resultSet.next()
                        ? new TaskState(
                                resultSet.getString("tenant_id"),
                                resultSet.getString("current_attempt_id"),
                                resultSet.getString("status"),
                                resultSet.getString("result_sha256"),
                                resultSet.getString("request_json"),
                                resultSet.getTimestamp("created_at").toInstant()
                        )
                        : null,
                result.taskId(),
                result.tenantId()
        );
        if (task == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "task not found");
        }
        if (!task.attemptId().equals(result.attemptId())) {
            throw new ApiException(HttpStatus.CONFLICT, "attempt is not current");
        }
        if ("COMPLETED".equals(task.status())) {
            if (constantEquals(task.resultSha256(), result.resultSha256())) {
                return;
            }
            throw new ApiException(HttpStatus.CONFLICT, "task has a different result");
        }
        if (!"QUEUED".equals(task.status()) && !"DISPATCHED".equals(task.status())) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "task is already in terminal state " + task.status()
            );
        }
        if (!"COMPLETED".equals(result.status())) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "only COMPLETED is supported");
        }
        validateResult(result, task.requestJson());

        String resultJson = writeJson(result);
        int changed = jdbc.update(
                """
                UPDATE inference_tasks
                SET status = 'COMPLETED', result_json = ?, result_sha256 = ?,
                    completed_at = ?, error_message = NULL, version = version + 1
                WHERE id = ? AND tenant_id = ? AND current_attempt_id = ?
                  AND status IN ('QUEUED', 'DISPATCHED')
                """,
                resultJson,
                result.resultSha256(),
                result.finishedAt(),
                result.taskId(),
                result.tenantId(),
                result.attemptId()
        );
        if (changed != 1) {
            throw new ApiException(HttpStatus.CONFLICT, "task changed concurrently");
        }
        jdbc.update(
                """
                UPDATE task_attempts
                SET status = 'COMPLETED', completed_at = ?
                WHERE id = ? AND task_id = ? AND tenant_id = ?
                """,
                result.finishedAt(),
                result.attemptId(),
                result.taskId(),
                result.tenantId()
        );
        for (Map.Entry<String, Double> metric : result.aggregateMetrics().entrySet()) {
            jdbc.update(
                    """
                    INSERT INTO evaluation_results (
                        task_id, tenant_id, metric_name, metric_value
                    ) VALUES (?, ?, ?, ?)
                    ON DUPLICATE KEY UPDATE metric_value = ?
                    """,
                    result.taskId(),
                    result.tenantId(),
                    metric.getKey(),
                    metric.getValue(),
                    metric.getValue()
            );
        }
        TransactionSynchronizationManager.registerSynchronization(
                new TransactionSynchronization() {
                    @Override
                    public void afterCommit() {
                        quota.release(result.tenantId(), result.taskId());
                        metrics.taskCompleted(
                                Duration.between(task.createdAt(), result.finishedAt())
                        );
                    }
                }
        );
    }

    private String writeJson(Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (Exception exception) {
            throw new IllegalStateException("cannot serialize result JSON", exception);
        }
    }

    private void validateResult(TaskResultRequest result, String requestJson) {
        if (result.finishedAt().isBefore(result.startedAt())) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "finished_at must not precede started_at"
            );
        }
        TaskContracts.CreateTaskRequest request;
        try {
            request = json.readValue(requestJson, TaskContracts.CreateTaskRequest.class);
        } catch (Exception exception) {
            throw new IllegalStateException("stored request JSON is invalid", exception);
        }

        List<String> expectedItemIds = request.items().stream()
                .map(TaskContracts.InferenceItemRequest::itemId)
                .toList();
        List<String> actualItemIds = result.predictions().stream()
                .map(TaskContracts.PredictionResult::itemId)
                .toList();
        if (!expectedItemIds.equals(actualItemIds)
                || new HashSet<>(actualItemIds).size() != actualItemIds.size()) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "predictions must match submitted items in order"
            );
        }

        Set<String> requestedMetrics = Set.copyOf(request.evaluation().metrics());
        boolean anyReference = false;
        for (int index = 0; index < request.items().size(); index++) {
            TaskContracts.InferenceItemRequest item = request.items().get(index);
            TaskContracts.PredictionResult prediction = result.predictions().get(index);
            Map<String, Double> metrics = prediction.metrics();
            if (item.reference() == null) {
                if (!metrics.isEmpty()) {
                    throw new ApiException(
                            HttpStatus.BAD_REQUEST,
                            "prediction without a reference must not contain metrics"
                    );
                }
            } else {
                anyReference = true;
                if (!metrics.keySet().equals(requestedMetrics)) {
                    throw new ApiException(
                            HttpStatus.BAD_REQUEST,
                            "prediction metrics do not match the task request"
                    );
                }
            }
            assertFiniteMetrics(metrics);
            validateRuntime(prediction.runtime(), request.model());
        }
        Set<String> expectedAggregate = anyReference ? requestedMetrics : Set.of();
        if (!result.aggregateMetrics().keySet().equals(expectedAggregate)) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "aggregate metrics do not match the task request"
            );
        }
        assertFiniteMetrics(result.aggregateMetrics());
    }

    private void validateRuntime(
            TaskContracts.InferenceRuntime runtime,
            TaskContracts.ModelRequest model
    ) {
        if (!"nano_vllm".equals(model.backend())) {
            if (runtime != null) {
                throw new ApiException(
                        HttpStatus.BAD_REQUEST,
                        "runtime metrics are only accepted for nano_vllm"
                );
            }
            return;
        }
        if (runtime == null) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "nano_vllm predictions must include runtime metrics"
            );
        }
        if (!model.schedulerPolicy().equals(runtime.schedulerPolicy())) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "runtime scheduler policy does not match the task request"
            );
        }
        if (!Double.isFinite(runtime.ttftMs())
                || !Double.isFinite(runtime.elapsedMs())
                || runtime.ttftMs() < 0.0
                || runtime.elapsedMs() < 0.0
                || (runtime.meanItlMs() != null
                    && (!Double.isFinite(runtime.meanItlMs()) || runtime.meanItlMs() < 0.0))) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "runtime metrics must be finite non-negative numbers"
            );
        }
    }

    private void assertFiniteMetrics(Map<String, Double> metrics) {
        for (Map.Entry<String, Double> metric : metrics.entrySet()) {
            Double value = metric.getValue();
            if (value == null || !Double.isFinite(value) || value < 0.0 || value > 1.0) {
                throw new ApiException(
                        HttpStatus.BAD_REQUEST,
                        "metric values must be finite numbers from 0 to 1"
                );
            }
        }
    }

    private boolean constantEquals(String left, String right) {
        if (left == null || right == null) {
            return false;
        }
        return MessageDigest.isEqual(
                left.getBytes(StandardCharsets.US_ASCII),
                right.getBytes(StandardCharsets.US_ASCII)
        );
    }

    private record TaskState(
            String tenantId,
            String attemptId,
            String status,
            String resultSha256,
            String requestJson,
            Instant createdAt
    ) {
    }
}
