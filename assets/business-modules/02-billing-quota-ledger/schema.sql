PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS billing_plans (
    plan_id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    monthly_limit_micro_usd INTEGER NOT NULL CHECK (monthly_limit_micro_usd >= 0),
    max_concurrent_runs INTEGER NOT NULL DEFAULT 1 CHECK (max_concurrent_runs >= 1),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS billing_quota_pools (
    pool_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    limit_micro_usd INTEGER NOT NULL CHECK (limit_micro_usd >= 0),
    reserved_micro_usd INTEGER NOT NULL DEFAULT 0 CHECK (reserved_micro_usd >= 0),
    settled_micro_usd INTEGER NOT NULL DEFAULT 0 CHECK (settled_micro_usd >= 0),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'exhausted', 'frozen')),
    updated_at TEXT NOT NULL,
    FOREIGN KEY (plan_id) REFERENCES billing_plans(plan_id) ON DELETE RESTRICT,
    UNIQUE (tenant_id, period_start, period_end)
);

CREATE TABLE IF NOT EXISTS billing_reservations (
    reservation_id TEXT PRIMARY KEY,
    pool_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    estimated_micro_usd INTEGER NOT NULL CHECK (estimated_micro_usd >= 0),
    settled_micro_usd INTEGER NOT NULL DEFAULT 0 CHECK (settled_micro_usd >= 0),
    status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'refunded', 'unknown_pending')),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (pool_id) REFERENCES billing_quota_pools(pool_id) ON DELETE RESTRICT,
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS billing_ledger_entries (
    entry_id TEXT PRIMARY KEY,
    pool_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    reservation_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    entry_type TEXT NOT NULL CHECK (entry_type IN ('reserve', 'settle', 'refund', 'adjustment')),
    delta_micro_usd INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (pool_id) REFERENCES billing_quota_pools(pool_id) ON DELETE RESTRICT,
    FOREIGN KEY (reservation_id) REFERENCES billing_reservations(reservation_id) ON DELETE RESTRICT,
    UNIQUE (tenant_id, idempotency_key, entry_type)
);

CREATE INDEX IF NOT EXISTS idx_billing_quota_pools_tenant ON billing_quota_pools(tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_billing_reservations_run ON billing_reservations(tenant_id, run_id, status);
CREATE INDEX IF NOT EXISTS idx_billing_ledger_tenant_created ON billing_ledger_entries(tenant_id, created_at);
