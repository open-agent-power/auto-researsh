PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS kb_documents (
    doc_id TEXT PRIMARY KEY,
    vertical TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('raw', 'candidate', 'verified', 'stale', 'deprecated')),
    source_path TEXT NOT NULL,
    code_anchors_json TEXT NOT NULL DEFAULT '[]',
    ttl_days INTEGER NOT NULL DEFAULT 180 CHECK (ttl_days >= 0),
    content_sha256 TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    disclosure_level TEXT NOT NULL CHECK (disclosure_level IN ('L0', 'L1', 'L2', 'L3')),
    token_estimate INTEGER NOT NULL DEFAULT 0 CHECK (token_estimate >= 0),
    chunk_text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (doc_id) REFERENCES kb_documents(doc_id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
    chunk_id UNINDEXED,
    doc_id UNINDEXED,
    title,
    chunk_text
);

CREATE TABLE IF NOT EXISTS kb_retrieval_logs (
    log_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    query_text TEXT NOT NULL,
    vertical_scope TEXT NOT NULL DEFAULT '',
    refusal_floor REAL NOT NULL DEFAULT 0.8,
    returned_doc_ids_json TEXT NOT NULL DEFAULT '[]',
    budget_chars_used INTEGER NOT NULL DEFAULT 0 CHECK (budget_chars_used >= 0),
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_feedback_weights (
    doc_id TEXT PRIMARY KEY,
    approved_hits INTEGER NOT NULL DEFAULT 0 CHECK (approved_hits >= 0),
    blamed_hits INTEGER NOT NULL DEFAULT 0 CHECK (blamed_hits >= 0),
    suppressed INTEGER NOT NULL DEFAULT 0 CHECK (suppressed IN (0, 1)),
    weight_delta REAL NOT NULL DEFAULT 0.0,
    last_feedback_at TEXT NOT NULL,
    FOREIGN KEY (doc_id) REFERENCES kb_documents(doc_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_kb_docs_vertical_status ON kb_documents(vertical, status);
CREATE INDEX IF NOT EXISTS idx_kb_logs_run ON kb_retrieval_logs(run_id, recorded_at);
