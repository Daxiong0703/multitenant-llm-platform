package com.example.llmplatform.tenant;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class ApiKeyHasherTest {
    @Test
    void developmentKeyMatchesTheSeedMigration() {
        assertEquals(
                "5cfb4012914fb629cdffedbed53ac22ca67cf94018009701b231f9ddb9b8cc7a",
                ApiKeyHasher.sha256("dev-tenant-key")
        );
    }
}
