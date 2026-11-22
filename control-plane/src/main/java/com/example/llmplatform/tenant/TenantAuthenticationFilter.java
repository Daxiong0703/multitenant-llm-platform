package com.example.llmplatform.tenant;

import java.io.IOException;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
public class TenantAuthenticationFilter extends OncePerRequestFilter {
    private static final String API_KEY_HEADER = "X-Api-Key";

    private final TenantRepository tenants;

    public TenantAuthenticationFilter(TenantRepository tenants) {
        this.tenants = tenants;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return path.startsWith("/internal/")
                || path.startsWith("/actuator/")
                || path.startsWith("/assets/")
                || path.equals("/")
                || path.equals("/index.html")
                || path.equals("/favicon.svg")
                || path.equals("/error");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain
    ) throws ServletException, IOException {
        String apiKey = request.getHeader(API_KEY_HEADER);
        if (apiKey == null || apiKey.isBlank()) {
            response.sendError(HttpStatus.UNAUTHORIZED.value(), "missing X-Api-Key");
            return;
        }
        TenantPrincipal tenant = tenants.findActiveByApiKeyHash(ApiKeyHasher.sha256(apiKey))
                .orElse(null);
        if (tenant == null) {
            response.setHeader(HttpHeaders.WWW_AUTHENTICATE, "ApiKey");
            response.sendError(HttpStatus.UNAUTHORIZED.value(), "invalid API key");
            return;
        }
        try {
            TenantContext.set(tenant);
            filterChain.doFilter(request, response);
        } finally {
            TenantContext.clear();
        }
    }
}
