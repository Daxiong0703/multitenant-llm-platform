package com.example.llmplatform.tenant;

public final class TenantContext {
    private static final ThreadLocal<TenantPrincipal> CURRENT = new ThreadLocal<>();

    private TenantContext() {
    }

    public static void set(TenantPrincipal tenant) {
        CURRENT.set(tenant);
    }

    public static TenantPrincipal require() {
        TenantPrincipal tenant = CURRENT.get();
        if (tenant == null) {
            throw new IllegalStateException("tenant context is missing");
        }
        return tenant;
    }

    public static void clear() {
        CURRENT.remove();
    }
}
