package com.example.llmplatform.tenant;

import java.util.List;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class TenantRepository {
    private final JdbcTemplate jdbcTemplate;

    public TenantRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public Optional<TenantPrincipal> findActiveByApiKeyHash(String apiKeyHash) {
        List<TenantPrincipal> rows = jdbcTemplate.query(
                """
                SELECT id, name, max_concurrent_tasks
                FROM tenants
                WHERE api_key_sha256 = ? AND active = TRUE
                """,
                (resultSet, rowNum) -> new TenantPrincipal(
                        resultSet.getString("id"),
                        resultSet.getString("name"),
                        resultSet.getInt("max_concurrent_tasks")
                ),
                apiKeyHash
        );
        return rows.stream().findFirst();
    }
}
