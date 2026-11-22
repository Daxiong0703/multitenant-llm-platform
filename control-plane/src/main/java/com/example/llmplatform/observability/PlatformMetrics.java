package com.example.llmplatform.observability;

import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.stereotype.Component;

@Component
public class PlatformMetrics {
    private final Counter submitted;
    private final Counter completed;
    private final Counter failed;
    private final Counter quotaAdded;
    private final Counter quotaRemoved;
    private final Counter quotaErrors;
    private final Timer lifecycle;
    private final AtomicInteger activeTasks = new AtomicInteger();
    private final AtomicInteger reservedTasks = new AtomicInteger();
    private final AtomicInteger pendingOutbox = new AtomicInteger();

    public PlatformMetrics(MeterRegistry registry) {
        submitted = Counter.builder("llm.tasks.submitted")
                .description("Tasks durably accepted by the control plane")
                .register(registry);
        completed = Counter.builder("llm.tasks.completed")
                .description("Tasks committed in the completed state")
                .register(registry);
        failed = Counter.builder("llm.tasks.failed")
                .description("Tasks committed in the failed state")
                .register(registry);
        quotaAdded = Counter.builder("llm.quota.reconciliation.added")
                .description("Missing Redis task reservations restored from MySQL")
                .register(registry);
        quotaRemoved = Counter.builder("llm.quota.reconciliation.removed")
                .description("Terminal Redis task reservations removed during reconciliation")
                .register(registry);
        quotaErrors = Counter.builder("llm.quota.reconciliation.errors")
                .description("Quota reconciliation cycles that encountered an error")
                .register(registry);
        lifecycle = Timer.builder("llm.task.lifecycle")
                .description("Time from task creation to a terminal state")
                .publishPercentileHistogram()
                .register(registry);
        registry.gauge("llm.tasks.active", activeTasks);
        registry.gauge("llm.quota.reserved", reservedTasks);
        registry.gauge("llm.outbox.pending", pendingOutbox);
    }

    public void taskSubmitted() {
        submitted.increment();
    }

    public void taskCompleted(Duration duration) {
        completed.increment();
        lifecycle.record(nonNegative(duration));
    }

    public void taskFailed(Duration duration) {
        failed.increment();
        lifecycle.record(nonNegative(duration));
    }

    public void reconciliation(int added, int removed) {
        if (added > 0) {
            quotaAdded.increment(added);
        }
        if (removed > 0) {
            quotaRemoved.increment(removed);
        }
    }

    public void reconciliationError() {
        quotaErrors.increment();
    }

    public void snapshot(int active, int reserved, int outbox) {
        activeTasks.set(active);
        reservedTasks.set(reserved);
        pendingOutbox.set(outbox);
    }

    private Duration nonNegative(Duration value) {
        return value.isNegative() ? Duration.ZERO : value;
    }
}
