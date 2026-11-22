package com.example.llmplatform.task;

import java.time.Duration;
import java.time.Instant;

import com.example.llmplatform.observability.PlatformMetrics;
import com.example.llmplatform.quota.QuotaService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

@Service
public class WorkerFailureService {
    private static final Logger log = LoggerFactory.getLogger(WorkerFailureService.class);
    private static final int MAX_ERROR_LENGTH = 1000;

    private final JdbcTemplate jdbc;
    private final QuotaService quota;
    private final PlatformMetrics metrics;

    public WorkerFailureService(
            JdbcTemplate jdbc,
            QuotaService quota,
            PlatformMetrics metrics
    ) {
        this.jdbc = jdbc;
        this.quota = quota;
        this.metrics = metrics;
    }

    @Transactional
    public void fail(
            String taskId,
            String attemptId,
            String tenantId,
            String errorMessage
    ) {
        FailureState state = jdbc.query(
                """
                SELECT current_attempt_id, status, created_at
                FROM inference_tasks
                WHERE id = ? AND tenant_id = ?
                FOR UPDATE
                """,
                resultSet -> resultSet.next()
                        ? new FailureState(
                                resultSet.getString("current_attempt_id"),
                                resultSet.getString("status"),
                                resultSet.getTimestamp("created_at").toInstant()
                        )
                        : null,
                taskId,
                tenantId
        );
        if (state == null) {
            log.warn("Ignoring dead letter for unknown task {} in tenant {}", taskId, tenantId);
            return;
        }
        if (!state.attemptId().equals(attemptId)) {
            log.warn(
                    "Ignoring stale dead letter for task {} attempt {}; current attempt is {}",
                    taskId,
                    attemptId,
                    state.attemptId()
            );
            return;
        }
        if ("COMPLETED".equals(state.status()) || "FAILED".equals(state.status())) {
            return;
        }

        String safeError = safeMessage(errorMessage);
        int changed = jdbc.update(
                """
                UPDATE inference_tasks
                SET status = 'FAILED', error_message = ?,
                    completed_at = CURRENT_TIMESTAMP(6), version = version + 1
                WHERE id = ? AND tenant_id = ? AND current_attempt_id = ?
                  AND status NOT IN ('COMPLETED', 'FAILED')
                """,
                safeError,
                taskId,
                tenantId,
                attemptId
        );
        if (changed != 1) {
            throw new IllegalStateException("task changed while applying dead-letter failure");
        }
        jdbc.update(
                """
                UPDATE task_attempts
                SET status = 'FAILED', error_message = ?,
                    completed_at = CURRENT_TIMESTAMP(6)
                WHERE id = ? AND task_id = ? AND tenant_id = ?
                """,
                safeError,
                attemptId,
                taskId,
                tenantId
        );
        TransactionSynchronizationManager.registerSynchronization(
                new TransactionSynchronization() {
                    @Override
                    public void afterCommit() {
                        quota.release(tenantId, taskId);
                        metrics.taskFailed(
                                Duration.between(state.createdAt(), Instant.now())
                        );
                    }
                }
        );
    }

    static String safeMessage(String value) {
        String message = value == null || value.isBlank()
                ? "task moved to the dead-letter queue"
                : value.strip();
        return message.length() <= MAX_ERROR_LENGTH
                ? message
                : message.substring(0, MAX_ERROR_LENGTH);
    }

    private record FailureState(String attemptId, String status, Instant createdAt) {
    }
}
