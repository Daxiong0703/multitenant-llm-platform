package com.example.llmplatform.quota;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.example.llmplatform.observability.PlatformMetrics;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class QuotaReconciliationService {
    private static final Logger log = LoggerFactory.getLogger(
            QuotaReconciliationService.class
    );
    private static final Set<String> TERMINAL = Set.of("COMPLETED", "FAILED");

    private final JdbcTemplate jdbc;
    private final QuotaService quota;
    private final PlatformMetrics metrics;

    public QuotaReconciliationService(
            JdbcTemplate jdbc,
            QuotaService quota,
            PlatformMetrics metrics
    ) {
        this.jdbc = jdbc;
        this.quota = quota;
        this.metrics = metrics;
    }

    @Scheduled(
            initialDelayString = "${platform.quota-reconcile-initial-delay-ms:5000}",
            fixedDelayString = "${platform.quota-reconcile-delay-ms:10000}"
    )
    public void reconcile() {
        int activeTotal = 0;
        int reservedTotal = 0;
        int addedTotal = 0;
        int removedTotal = 0;
        try {
            List<String> tenants = jdbc.queryForList(
                    "SELECT id FROM tenants WHERE active = TRUE",
                    String.class
            );
            for (String tenantId : tenants) {
                Set<String> active = new HashSet<>(jdbc.queryForList(
                        """
                        SELECT id FROM inference_tasks
                        WHERE tenant_id = ? AND status IN ('QUEUED', 'DISPATCHED')
                        """,
                        String.class,
                        tenantId
                ));
                Set<String> current = quota.reservations(tenantId);
                Map<String, String> knownStatuses = loadKnownStatuses(
                        tenantId,
                        current,
                        active
                );
                ReconciliationPlan plan = plan(active, current, knownStatuses);
                addedTotal += quota.addReservations(tenantId, plan.additions());
                removedTotal += quota.removeReservations(tenantId, plan.removals());
                activeTotal += active.size();
                reservedTotal += quota.reservations(tenantId).size();
            }
            Integer pending = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM outbox_events WHERE published_at IS NULL",
                    Integer.class
            );
            metrics.reconciliation(addedTotal, removedTotal);
            metrics.snapshot(
                    activeTotal,
                    reservedTotal,
                    pending == null ? 0 : pending
            );
        } catch (DataAccessException exception) {
            metrics.reconciliationError();
            log.warn("Quota reconciliation failed; the next cycle will retry", exception);
        }
    }

    private Map<String, String> loadKnownStatuses(
            String tenantId,
            Set<String> current,
            Set<String> active
    ) {
        Map<String, String> statuses = new HashMap<>();
        for (String taskId : current) {
            if (active.contains(taskId)) {
                statuses.put(taskId, "ACTIVE");
                continue;
            }
            List<String> rows = jdbc.queryForList(
                    "SELECT status FROM inference_tasks WHERE tenant_id = ? AND id = ?",
                    String.class,
                    tenantId,
                    taskId
            );
            if (!rows.isEmpty()) {
                statuses.put(taskId, rows.getFirst());
            }
        }
        return statuses;
    }

    static ReconciliationPlan plan(
            Set<String> active,
            Set<String> current,
            Map<String, String> knownStatuses
    ) {
        Set<String> additions = new HashSet<>(active);
        additions.removeAll(current);

        Set<String> removals = new HashSet<>();
        for (String taskId : current) {
            String status = knownStatuses.get(taskId);
            if (status != null && TERMINAL.contains(status)) {
                removals.add(taskId);
            }
        }
        return new ReconciliationPlan(Set.copyOf(additions), Set.copyOf(removals));
    }

    record ReconciliationPlan(Set<String> additions, Set<String> removals) {
    }
}
