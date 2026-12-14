PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS feature_flags (
    flag_key TEXT PRIMARY KEY,
    tenant_scope TEXT NOT NULL DEFAULT 'global',
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    rollout_percent INTEGER NOT NULL DEFAULT 0 CHECK (rollout_percent >= 0 AND rollout_percent <= 100),
    kill_switch INTEGER NOT NULL DEFAULT 0 CHECK (kill_switch IN (0, 1)),
    rules_json TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS flag_config_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    flag_key TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version >= 1),
    snapshot_sha256 TEXT NOT NULL CHECK (length(snapshot_sha256) = 64),
    config_json TEXT NOT NULL,
    published_by TEXT NOT NULL,
    published_at TEXT NOT NULL,
    FOREIGN KEY (flag_key) REFERENCES feature_flags(flag_key) ON DELETE CASCADE,
    UNIQUE (flag_key, version)
);

CREATE TABLE IF NOT EXISTS ab_experiments (
    experiment_id TEXT PRIMARY KEY,
    flag_key TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    variants_json TEXT NOT NULL,
    traffic_bps INTEGER NOT NULL DEFAULT 10000 CHECK (traffic_bps >= 0 AND traffic_bps <= 10000),
    status TEXT NOT NULL CHECK (status IN ('draft', 'running', 'paused', 'concluded')),
    started_at TEXT NOT NULL DEFAULT '',
    ended_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (flag_key) REFERENCES feature_flags(flag_key) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS ab_exposure_logs (
    exposure_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    subject_hash TEXT NOT NULL CHECK (length(subject_hash) = 64),
    variant_key TEXT NOT NULL,
    config_version INTEGER NOT NULL CHECK (config_version >= 1),
    exposed_at TEXT NOT NULL,
    FOREIGN KEY (experiment_id) REFERENCES ab_experiments(experiment_id) ON DELETE CASCADE,
    UNIQUE (experiment_id, tenant_id, subject_hash)
);

CREATE TABLE IF NOT EXISTS slo_budget_alerts (
    alert_id TEXT PRIMARY KEY,
    service_name TEXT NOT NULL,
    slo_name TEXT NOT NULL,
    window_minutes INTEGER NOT NULL CHECK (window_minutes >= 1),
    error_budget_remaining_bps INTEGER NOT NULL,
    burn_rate_milli INTEGER NOT NULL CHECK (burn_rate_milli >= 0),
    severity TEXT NOT NULL CHECK (severity IN ('page', 'ticket', 'resolved')),
    status TEXT NOT NULL CHECK (status IN ('firing', 'acknowledged', 'resolved')),
    triggered_at TEXT NOT NULL,
    resolved_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_ab_exposure_exp_variant ON ab_exposure_logs(experiment_id, variant_key, exposed_at);
CREATE INDEX IF NOT EXISTS idx_slo_alerts_status ON slo_budget_alerts(service_name, status, triggered_at);
