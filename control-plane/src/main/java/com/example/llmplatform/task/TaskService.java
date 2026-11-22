package com.example.llmplatform.task;

import static com.example.llmplatform.task.TaskContracts.CallbackMessage;
import static com.example.llmplatform.task.TaskContracts.CreateTaskRequest;
import static com.example.llmplatform.task.TaskContracts.TaskEnvelopeMessage;
import static com.example.llmplatform.task.TaskContracts.TaskPage;
import static com.example.llmplatform.task.TaskContracts.TaskSummary;
import static com.example.llmplatform.task.TaskContracts.TaskView;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.HexFormat;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;

import com.example.llmplatform.api.ApiException;
import com.example.llmplatform.observability.PlatformMetrics;
import com.example.llmplatform.quota.QuotaService;
import com.example.llmplatform.tenant.TenantPrincipal;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Service
public class TaskService {
    private static final String CALLBACK_PATH = "/internal/v1/attempts/results";
    private static final Set<String> TASK_STATUSES = Set.of(
            "QUEUED",
            "DISPATCHED",
            "COMPLETED",
            "FAILED"
    );

    private final JdbcTemplate jdbc;
    private final JsonMapper json;
    private final QuotaService quota;
    private final PlatformMetrics metrics;

    public TaskService(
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

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public TaskView create(
            TenantPrincipal tenant,
            String idempotencyKey,
            CreateTaskRequest request
    ) {
        if (idempotencyKey == null || idempotencyKey.isBlank()
                || idempotencyKey.length() > 128) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "Idempotency-Key must contain 1 to 128 characters"
            );
        }
        if (request.evaluation().metrics().size()
                != request.evaluation().metrics().stream().distinct().count()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "evaluation metrics must be unique");
        }
        if (!"nano_vllm".equals(request.model().backend())
                && !"upstream".equals(request.model().schedulerPolicy())) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "scheduler_policy is only configurable for nano_vllm"
            );
        }
        if ("nano_vllm".equals(request.model().backend())
                && request.generation().temperature() <= 1.0e-10) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "nano_vllm requires temperature greater than 1e-10"
            );
        }
        if (request.items().size()
                != request.items().stream().map(item -> item.itemId()).distinct().count()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "item_id values must be unique");
        }

        String requestJson = writeJson(request);
        String requestHash = sha256(requestJson);
        Optional<TaskView> existing = findByIdempotencyKey(tenant.id(), idempotencyKey);
        if (existing.isPresent()) {
            assertSamePayload(tenant.id(), idempotencyKey, requestHash);
            return existing.get();
        }

        String taskId = UUID.randomUUID().toString();
        String attemptId = UUID.randomUUID().toString();
        String eventId = UUID.randomUUID().toString();
        quota.reserve(tenant.id(), taskId, tenant.maxConcurrentTasks());
        AtomicBoolean quotaHeld = new AtomicBoolean(true);
        releaseQuotaOnRollback(tenant.id(), taskId, quotaHeld);

        Instant now = Instant.now();
        TaskEnvelopeMessage envelope = new TaskEnvelopeMessage(
                1,
                eventId,
                taskId,
                attemptId,
                tenant.id(),
                now,
                request.model(),
                request.generation(),
                request.evaluation(),
                request.items(),
                new CallbackMessage(CALLBACK_PATH)
        );

        try {
            jdbc.update(
                    """
                    INSERT INTO inference_tasks (
                        id, tenant_id, idempotency_key, request_sha256, status,
                        model_backend, model_name, request_json, current_attempt_id
                    ) VALUES (?, ?, ?, ?, 'QUEUED', ?, ?, ?, ?)
                    """,
                    taskId,
                    tenant.id(),
                    idempotencyKey,
                    requestHash,
                    request.model().backend(),
                    request.model().model(),
                    requestJson,
                    attemptId
            );
        } catch (DuplicateKeyException conflict) {
            releaseQuota(tenant.id(), taskId, quotaHeld);
            assertSamePayload(tenant.id(), idempotencyKey, requestHash);
            return findByIdempotencyKey(tenant.id(), idempotencyKey)
                    .orElseThrow(() -> new ApiException(
                            HttpStatus.INTERNAL_SERVER_ERROR,
                            "idempotent task disappeared after conflict"
                    ));
        }

        jdbc.update(
                """
                INSERT INTO task_attempts (id, task_id, tenant_id, attempt_no, status)
                VALUES (?, ?, ?, 1, 'QUEUED')
                """,
                attemptId,
                taskId,
                tenant.id()
        );
        jdbc.update(
                """
                INSERT INTO outbox_events (
                    id, aggregate_id, tenant_id, event_type, payload_json
                ) VALUES (?, ?, ?, 'TASK_REQUESTED_V1', ?)
                """,
                eventId,
                taskId,
                tenant.id(),
                writeJson(envelope)
        );
        recordSubmissionAfterCommit();
        return requireById(tenant.id(), taskId);
    }

    public TaskView requireById(String tenantId, String taskId) {
        return findById(tenantId, taskId).orElseThrow(
                () -> new ApiException(HttpStatus.NOT_FOUND, "task not found")
        );
    }

    public Optional<TaskView> findById(String tenantId, String taskId) {
        return queryOne(
                """
                SELECT * FROM inference_tasks WHERE tenant_id = ? AND id = ?
                """,
                tenantId,
                taskId
        );
    }

    public TaskPage list(String tenantId, String status, int page, int size) {
        if (page < 0) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "page must not be negative");
        }
        if (size < 1 || size > 100) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "size must be between 1 and 100");
        }
        String normalizedStatus = status == null || status.isBlank()
                ? null
                : status.strip().toUpperCase(java.util.Locale.ROOT);
        if (normalizedStatus != null && !TASK_STATUSES.contains(normalizedStatus)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "unsupported task status");
        }
        long offset = (long) page * size;
        if (offset > Integer.MAX_VALUE) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "page is too large");
        }

        String filter = normalizedStatus == null ? "" : " AND status = ?";
        Object[] countArgs = normalizedStatus == null
                ? new Object[]{tenantId}
                : new Object[]{tenantId, normalizedStatus};
        Long total = jdbc.queryForObject(
                "SELECT COUNT(*) FROM inference_tasks WHERE tenant_id = ?" + filter,
                Long.class,
                countArgs
        );
        Object[] listArgs = normalizedStatus == null
                ? new Object[]{tenantId, size, (int) offset}
                : new Object[]{tenantId, normalizedStatus, size, (int) offset};
        List<TaskSummary> items = jdbc.query(
                """
                SELECT id, status, model_backend, model_name, error_message,
                       created_at, updated_at, completed_at
                FROM inference_tasks
                WHERE tenant_id = ?
                """ + filter + """

                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (resultSet, rowNum) -> new TaskSummary(
                        resultSet.getString("id"),
                        resultSet.getString("status"),
                        resultSet.getString("model_backend"),
                        resultSet.getString("model_name"),
                        resultSet.getString("error_message"),
                        toInstant(resultSet.getTimestamp("created_at")),
                        toInstant(resultSet.getTimestamp("updated_at")),
                        toInstant(resultSet.getTimestamp("completed_at"))
                ),
                listArgs
        );
        return new TaskPage(items, page, size, total == null ? 0L : total);
    }

    private Optional<TaskView> findByIdempotencyKey(String tenantId, String key) {
        return queryOne(
                """
                SELECT * FROM inference_tasks
                WHERE tenant_id = ? AND idempotency_key = ?
                """,
                tenantId,
                key
        );
    }

    private Optional<TaskView> queryOne(String sql, Object... args) {
        List<TaskView> rows = jdbc.query(sql, (resultSet, rowNum) -> new TaskView(
                resultSet.getString("id"),
                resultSet.getString("tenant_id"),
                resultSet.getString("status"),
                resultSet.getString("model_backend"),
                resultSet.getString("model_name"),
                resultSet.getString("current_attempt_id"),
                readJson(resultSet.getString("request_json")),
                readNullableJson(resultSet.getString("result_json")),
                resultSet.getString("result_sha256"),
                resultSet.getString("error_message"),
                toInstant(resultSet.getTimestamp("created_at")),
                toInstant(resultSet.getTimestamp("updated_at")),
                toInstant(resultSet.getTimestamp("completed_at"))
        ), args);
        return rows.stream().findFirst();
    }

    private void assertSamePayload(String tenantId, String key, String requestHash) {
        String stored = jdbc.queryForObject(
                """
                SELECT request_sha256 FROM inference_tasks
                WHERE tenant_id = ? AND idempotency_key = ?
                """,
                String.class,
                tenantId,
                key
        );
        if (!MessageDigest.isEqual(
                requestHash.getBytes(StandardCharsets.US_ASCII),
                stored.getBytes(StandardCharsets.US_ASCII)
        )) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "Idempotency-Key is already bound to a different request"
            );
        }
    }

    private void releaseQuotaOnRollback(
            String tenantId,
            String taskId,
            AtomicBoolean held
    ) {
        TransactionSynchronizationManager.registerSynchronization(
                new TransactionSynchronization() {
                    @Override
                    public void afterCompletion(int status) {
                        if (status == STATUS_ROLLED_BACK && held.compareAndSet(true, false)) {
                            quota.release(tenantId, taskId);
                        }
                    }
                }
        );
    }

    private void releaseQuota(String tenantId, String taskId, AtomicBoolean held) {
        if (held.compareAndSet(true, false)) {
            quota.release(tenantId, taskId);
        }
    }

    private void recordSubmissionAfterCommit() {
        TransactionSynchronizationManager.registerSynchronization(
                new TransactionSynchronization() {
                    @Override
                    public void afterCommit() {
                        metrics.taskSubmitted();
                    }
                }
        );
    }

    private String writeJson(Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (Exception exception) {
            throw new IllegalStateException("cannot serialize task JSON", exception);
        }
    }

    private JsonNode readJson(String value) {
        try {
            return json.readTree(value);
        } catch (Exception exception) {
            throw new IllegalStateException("stored task JSON is invalid", exception);
        }
    }

    private JsonNode readNullableJson(String value) {
        return value == null ? null : readJson(value);
    }

    private static Instant toInstant(Timestamp value) {
        return value == null ? null : value.toInstant();
    }

    private static String sha256(String value) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(
                    digest.digest(value.getBytes(StandardCharsets.UTF_8))
            );
        } catch (NoSuchAlgorithmException exception) {
            throw new IllegalStateException("SHA-256 is unavailable", exception);
        }
    }
}
