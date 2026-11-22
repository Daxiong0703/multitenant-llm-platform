package com.example.llmplatform.quota;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.Map;
import java.util.Set;

import org.junit.jupiter.api.Test;

class QuotaReconciliationServiceTest {
    @Test
    void restoresActiveReservationsAndOnlyRemovesKnownTerminalTasks() {
        QuotaReconciliationService.ReconciliationPlan plan =
                QuotaReconciliationService.plan(
                        Set.of("active-present", "active-missing"),
                        Set.of("active-present", "terminal", "unknown"),
                        Map.of(
                                "active-present", "ACTIVE",
                                "terminal", "COMPLETED"
                        )
                );

        assertEquals(Set.of("active-missing"), plan.additions());
        assertEquals(Set.of("terminal"), plan.removals());
    }
}
