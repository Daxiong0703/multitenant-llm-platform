package com.example.llmplatform.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;

@ConfigurationProperties(prefix = "platform")
@Validated
public record PlatformProperties(
        @NotBlank String workerToken,
        @NotBlank String taskExchange,
        @NotBlank String taskQueue,
        @NotBlank String taskRoutingKey,
        @NotBlank String deadLetterExchange,
        @NotBlank String deadLetterQueue,
        @NotBlank String deadRoutingKey,
        @Min(100) long outboxDelayMs,
        @Min(60) long quotaTtlSeconds,
        @Min(1000) long quotaReconcileDelayMs,
        @Min(1000) long quotaReconcileInitialDelayMs
) {
}
