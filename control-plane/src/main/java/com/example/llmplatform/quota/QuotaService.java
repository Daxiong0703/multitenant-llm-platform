package com.example.llmplatform.quota;

import java.util.List;

import com.example.llmplatform.api.ApiException;
import com.example.llmplatform.config.PlatformProperties;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

@Service
public class QuotaService {
    private static final DefaultRedisScript<Long> RESERVE = new DefaultRedisScript<>("""
            local current = tonumber(redis.call('GET', KEYS[1]) or '0')
            local limit = tonumber(ARGV[1])
            if current >= limit then return 0 end
            local updated = redis.call('INCR', KEYS[1])
            redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
            return updated
            """, Long.class);
    private static final DefaultRedisScript<Long> RELEASE = new DefaultRedisScript<>("""
            local current = tonumber(redis.call('GET', KEYS[1]) or '0')
            if current <= 1 then
              redis.call('DEL', KEYS[1])
              return 0
            end
            return redis.call('DECR', KEYS[1])
            """, Long.class);

    private final StringRedisTemplate redis;
    private final PlatformProperties properties;

    public QuotaService(StringRedisTemplate redis, PlatformProperties properties) {
        this.redis = redis;
        this.properties = properties;
    }

    public void reserve(String tenantId, int maxConcurrent) {
        try {
            Long value = redis.execute(
                    RESERVE,
                    List.of(key(tenantId)),
                    Integer.toString(maxConcurrent),
                    Long.toString(properties.quotaTtlSeconds())
            );
            if (value == null || value == 0) {
                throw new ApiException(
                        HttpStatus.TOO_MANY_REQUESTS,
                        "tenant concurrent task quota exceeded"
                );
            }
        } catch (DataAccessException exception) {
            throw new ApiException(
                    HttpStatus.SERVICE_UNAVAILABLE,
                    "quota store is unavailable"
            );
        }
    }

    public void release(String tenantId) {
        try {
            redis.execute(RELEASE, List.of(key(tenantId)));
        } catch (DataAccessException ignored) {
            // The reservation has a TTL. A Redis outage must not roll back a
            // task result that is already durable in MySQL.
        }
    }

    private String key(String tenantId) {
        return "quota:tenant:" + tenantId + ":active-tasks";
    }
}
