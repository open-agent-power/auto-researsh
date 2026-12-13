PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS iam_tenants (
    tenant_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS iam_users (
    user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    external_subject TEXT UNIQUE,
    password_hash TEXT,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS iam_memberships (
    membership_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member', 'viewer')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES iam_tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES iam_users(user_id) ON DELETE CASCADE,
    UNIQUE (tenant_id, user_id)
);

CREATE TABLE IF NOT EXISTS iam_api_keys (
    key_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    created_by_user_id TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    scopes_json TEXT NOT NULL DEFAULT '[]',
    expires_at TEXT,
    revoked_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES iam_tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (created_by_user_id) REFERENCES iam_users(user_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS iam_audit_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('allow', 'deny')),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES iam_tenants(tenant_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_iam_memberships_tenant_user ON iam_memberships(tenant_id, user_id);
CREATE INDEX IF NOT EXISTS idx_iam_api_keys_tenant_prefix ON iam_api_keys(tenant_id, key_prefix);
CREATE INDEX IF NOT EXISTS idx_iam_audit_events_tenant_created ON iam_audit_events(tenant_id, created_at);
