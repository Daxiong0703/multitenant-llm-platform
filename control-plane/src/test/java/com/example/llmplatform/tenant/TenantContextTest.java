package com.example.llmplatform.tenant;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class TenantContextTest {
    @AfterEach
    void clearContext() {
        TenantContext.clear();
    }

    @Test
    void requireFailsClosedWithoutAnAuthenticatedTenant() {
        assertThrows(IllegalStateException.class, TenantContext::require);
    }

    @Test
    void setAndClearBoundTheTenantToTheCurrentThread() {
        TenantPrincipal tenant = new TenantPrincipal("tenant-1", "Tenant One", 2);
        TenantContext.set(tenant);

        assertEquals(tenant, TenantContext.require());
        TenantContext.clear();
        assertThrows(IllegalStateException.class, TenantContext::require);
    }
}
