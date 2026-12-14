PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS media_blobs (
    blob_sha256 TEXT PRIMARY KEY CHECK (length(blob_sha256) = 64),
    content_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    storage_key TEXT NOT NULL UNIQUE,
    ref_count INTEGER NOT NULL DEFAULT 0 CHECK (ref_count >= 0),
    gc_state TEXT NOT NULL DEFAULT 'active' CHECK (gc_state IN ('active', 'pending_gc', 'deleted')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_upload_sessions (
    session_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    expected_sha256 TEXT NOT NULL CHECK (length(expected_sha256) = 64),
    expected_size INTEGER NOT NULL CHECK (expected_size > 0),
    declared_mime TEXT NOT NULL,
    sniffed_mime TEXT NOT NULL DEFAULT '',
    parts_total INTEGER NOT NULL DEFAULT 1 CHECK (parts_total >= 1),
    parts_uploaded INTEGER NOT NULL DEFAULT 0 CHECK (parts_uploaded >= 0),
    status TEXT NOT NULL CHECK (status IN ('open', 'verifying', 'committed', 'aborted', 'expired')),
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS media_objects (
    object_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    blob_sha256 TEXT NOT NULL,
    filename_sanitized TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'tenant', 'signed_only')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (blob_sha256) REFERENCES media_blobs(blob_sha256) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS media_transform_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    object_id TEXT NOT NULL,
    transform_kind TEXT NOT NULL CHECK (transform_kind IN ('thumbnail', 'webp_optimize', 'video_poster')),
    target_spec_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'succeeded', 'failed')),
    output_blob_sha256 TEXT,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (object_id) REFERENCES media_objects(object_id) ON DELETE CASCADE,
    FOREIGN KEY (output_blob_sha256) REFERENCES media_blobs(blob_sha256) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS media_gc_ledger (
    gc_id TEXT PRIMARY KEY,
    blob_sha256 TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('marked_orphan', 'swept', 'restored')),
    reason TEXT NOT NULL,
    executed_at TEXT NOT NULL,
    FOREIGN KEY (blob_sha256) REFERENCES media_blobs(blob_sha256) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_media_sessions_tenant_status ON media_upload_sessions(tenant_id, status, expires_at);
CREATE INDEX IF NOT EXISTS idx_media_objects_tenant_blob ON media_objects(tenant_id, blob_sha256);
CREATE INDEX IF NOT EXISTS idx_media_blobs_gc_state ON media_blobs(gc_state, ref_count);
