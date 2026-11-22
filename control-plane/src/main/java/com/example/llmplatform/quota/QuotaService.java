package com.example.llmplatform.quota;

import java.time.Duration;
import java.util.Collections;
import java.util.List;
import java.util.Set;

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
            if redis.call('SISMEMBER', KEYS[1], ARGV[1]) == 1 then
              redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
              return redis.call('SCARD', KEYS[1])
            end
            local current = redis.call('SCARD', KEYS[1])
            local limit = tonumber(ARGV[2])
            if current >= limit then return 0 end
            redis.call('SADD', KEYS[1], ARGV[1])
            redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
            return current + 1
            """, Long.class);
    private static final DefaultRedisScript<Long> RELEASE = new DefaultRedisScript<>("""
            if redis.call('EXISTS', KEYS[1]) == 0 then return 0 end
            redis.call('SREM', KEYS[1], ARGV[1])
            local current = redis.call('SCARD', KEYS[1])
            if current == 0 then
              redis.call('DEL', KEYS[1])
              return 0
            end
            return current
            """, Long.class);

    private final StringRedisTemplate redis;
    private final PlatformProperties properties;

    public QuotaService(StringRedisTemplate redis, PlatformProperties properties) {
        this.redis = redis;
        this.properties = properties;
    }

    public void reserve(String tenantId, String taskId, int maxConcurrent) {
        try {
            Long value = redis.execute(
                    RESERVE,
                    List.of(key(tenantId)),
                    taskId,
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

    public void release(String tenantId, String taskId) {
        try {
            redis.execute(RELEASE, List.of(key(tenantId)), taskId);
        } catch (DataAccessException ignored) {
            // The reservation has a TTL. A Redis outage must not roll back a
            // task result that is already durable in MySQL.
        }
    }

    public Set<String> reservations(String tenantId) {
        Set<String> members = redis.opsForSet().members(key(tenantId));
        return members == null ? Set.of() : Collections.unmodifiableSet(members);
    }

    public int addReservations(String tenantId, Set<String> taskIds) {
        if (taskIds.isEmpty()) {
            return 0;
        }
        String redisKey = key(tenantId);
        Long added = redis.opsForSet().add(redisKey, taskIds.toArray(String[]::new));
        redis.expire(redisKey, Duration.ofSeconds(properties.quotaTtlSeconds()));
        return added == null ? 0 : Math.toIntExact(added);
    }

    public int removeReservations(String tenantId, Set<String> taskIds) {
        if (taskIds.isEmpty()) {
            return 0;
        }
        String redisKey = key(tenantId);
        Long removed = redis.opsForSet().remove(redisKey, taskIds.toArray());
        Long remaining = redis.opsForSet().size(redisKey);
        if (remaining != null && remaining == 0) {
            redis.delete(redisKey);
        }
        return removed == null ? 0 : Math.toIntExact(removed);
    }

    private String key(String tenantId) {
        return "quota:v2:tenant:" + tenantId + ":active-task-ids";
    }
}
