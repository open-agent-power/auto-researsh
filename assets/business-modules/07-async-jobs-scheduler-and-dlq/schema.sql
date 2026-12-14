PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS job_queues (
    queue_name TEXT PRIMARY KEY,
    max_concurrency INTEGER NOT NULL DEFAULT 4 CHECK (max_concurrency >= 1),
    default_lease_sec INTEGER NOT NULL DEFAULT 60 CHECK (default_lease_sec >= 5),
    max_attempts INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS async_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    queue_name TEXT NOT NULL,
    job_type TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'leased', 'completed', 'retry_wait', 'dead_letter')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
    run_after TEXT NOT NULL,
    lease_owner TEXT NOT NULL DEFAULT '',
    lease_token TEXT NOT NULL DEFAULT '',
    lease_expires_at TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    finalized_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (queue_name) REFERENCES job_queues(queue_name) ON DELETE RESTRICT,
    UNIQUE (tenant_id, queue_name, idempotency_key),
    CHECK ((finalized_at IS NULL AND state NOT IN ('completed', 'dead_letter')) OR (finalized_at IS NOT NULL AND state IN ('completed', 'dead_letter')))
);

CREATE TABLE IF NOT EXISTS job_lease_heartbeats (
    heartbeat_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    worker_id TEXT NOT NULL,
    lease_token TEXT NOT NULL,
    renewed_at TEXT NOT NULL,
    lease_expires_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES async_jobs(job_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS job_dlq_entries (
    dlq_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    queue_name TEXT NOT NULL,
    failure_reason TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    replay_count INTEGER NOT NULL DEFAULT 0 CHECK (replay_count >= 0),
    replayed_at TEXT NOT NULL DEFAULT '',
    replayed_by TEXT NOT NULL DEFAULT '',
    quarantined_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES async_jobs(job_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS job_replay_audit (
    audit_id TEXT PRIMARY KEY,
    dlq_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('requeued', 'skipped_duplicate', 'rejected')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (dlq_id) REFERENCES job_dlq_entries(dlq_id) ON DELETE CASCADE,
    UNIQUE (dlq_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_async_jobs_claim ON async_jobs(queue_name, state, run_after);
CREATE INDEX IF NOT EXISTS idx_async_jobs_lease ON async_jobs(state, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_job_dlq_tenant ON job_dlq_entries(tenant_id, quarantined_at);
