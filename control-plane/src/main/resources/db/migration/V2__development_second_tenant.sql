-- Development-only tenant used to verify tenant isolation.
-- API key: dev-tenant-b-key
INSERT INTO tenants (id, name, api_key_sha256, max_concurrent_tasks)
VALUES (
    '00000000-0000-0000-0000-000000000002',
    'Development Tenant B',
    '9352880387c9699af553429720a9fe538881388c41590b23cce3d7a260fca7bd',
    2
);
