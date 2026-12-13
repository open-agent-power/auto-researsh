PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS wf_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('human', 'issue', 'ci_failure', 'runtime_error', 'ux_feedback')),
    risk_tier TEXT NOT NULL CHECK (risk_tier IN ('L1', 'L2', 'L3')),
    fast_lane INTEGER NOT NULL DEFAULT 0 CHECK (fast_lane IN (0, 1)),
    current_stage TEXT NOT NULL CHECK (current_stage IN ('INTAKE', 'PREFLIGHT', 'EXECUTING', 'VERIFYING', 'DELIVERED', 'TRIPPED')),
    idempotency_key TEXT NOT NULL,
    base_commit TEXT NOT NULL DEFAULT '',
    trip_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS wf_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK (attempt >= 0),
    stage TEXT NOT NULL CHECK (stage IN ('INTAKE', 'PREFLIGHT', 'EXECUTING', 'VERIFYING', 'DELIVERED', 'TRIPPED')),
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES wf_runs(run_id) ON DELETE CASCADE,
    UNIQUE (run_id, attempt, stage)
);

CREATE TABLE IF NOT EXISTS wf_proof_bundles (
    bundle_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    gates_passed INTEGER NOT NULL CHECK (gates_passed >= 0),
    gates_total INTEGER NOT NULL CHECK (gates_total >= 0),
    bundle_sha256 TEXT NOT NULL,
    bundle_rel_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES wf_runs(run_id) ON DELETE CASCADE,
    UNIQUE (run_id, bundle_sha256)
);

CREATE TABLE IF NOT EXISTS wf_approvals (
    approval_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    bundle_id TEXT NOT NULL,
    reviewer_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected', 'changes_requested')),
    rationale TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    decided_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES wf_runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (bundle_id) REFERENCES wf_proof_bundles(bundle_id) ON DELETE RESTRICT,
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS wf_stream_events (
    seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES wf_runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_wf_runs_tenant_stage ON wf_runs(tenant_id, current_stage, updated_at);
CREATE INDEX IF NOT EXISTS idx_wf_checkpoints_run ON wf_checkpoints(run_id, created_at);
CREATE INDEX IF NOT EXISTS idx_wf_stream_events_replay ON wf_stream_events(tenant_id, run_id, seq_id);
