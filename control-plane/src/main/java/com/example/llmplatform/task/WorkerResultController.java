package com.example.llmplatform.task;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import com.example.llmplatform.api.ApiException;
import com.example.llmplatform.config.PlatformProperties;
import com.example.llmplatform.task.TaskContracts.TaskResultRequest;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/internal/v1/attempts")
public class WorkerResultController {
    private final WorkerResultService results;
    private final PlatformProperties properties;

    public WorkerResultController(
            WorkerResultService results,
            PlatformProperties properties
    ) {
        this.results = results;
        this.properties = properties;
    }

    @PostMapping("/results")
    void complete(
            @RequestHeader("X-Worker-Token") String workerToken,
            @RequestHeader("Idempotency-Key") String idempotencyKey,
            @Valid @RequestBody TaskResultRequest result
    ) {
        if (!constantEquals(workerToken, properties.workerToken())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "invalid worker token");
        }
        if (!idempotencyKey.equals(result.attemptId())) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "Idempotency-Key must equal attempt_id"
            );
        }
        results.complete(result);
    }

    private boolean constantEquals(String left, String right) {
        return MessageDigest.isEqual(
                left.getBytes(StandardCharsets.UTF_8),
                right.getBytes(StandardCharsets.UTF_8)
        );
    }
}
