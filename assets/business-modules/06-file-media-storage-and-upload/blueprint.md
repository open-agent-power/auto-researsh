# 06 File, Media Storage & Upload Module

## Domain Boundary
Owns SHA-256 content-addressed blobs (`media_blobs`), bounded multipart/presigned upload sessions (`media_upload_sessions`), tenant-scoped object pointers (`media_objects`), asynchronous media transform jobs (`media_transform_jobs`), and auditable orphan blob garbage collection (`media_gc_ledger`).

## Hard Invariants
1. **Content-Addressed Deduplication & Integrity**: Every stored blob is keyed by its verified 64-char hex SHA-256 digest (`blob_sha256`). Committing a session verifies `actual_sha256 == expected_sha256` and `actual_size == expected_size` before incrementing `ref_count`.
2. **Never Trust Client-Supplied MIME or Filenames**: Servers sniff magic bytes (`http.DetectContentType` / header signature) against an explicit allowlist, strip path separators from filenames, and disallow raw `text/html` or `image/svg+xml` inline serving.
3. **Two-Phase Orphan GC**: Deleting an object decrements `media_blobs.ref_count` inside `BEGIN IMMEDIATE`; only blobs with `ref_count = 0` past their grace period transition through `pending_gc -> deleted` with an immutable `media_gc_ledger` row.
4. **Bounded Streaming**: Upload handlers wrap request bodies with `http.MaxBytesReader` and stream chunks directly into temporary hashing writers rather than buffering full files in RAM.

## Upload & Verify Flow
```mermaid
sequenceDiagram
    participant Client
    participant API as Media Upload Service
    participant DB as SQLite/SQL Store
    Client->>API: POST /uploads/sessions (expected_sha256, size, idempotency_key)
    API->>DB: BEGIN IMMEDIATE -> INSERT media_upload_sessions (open)
    Client->>API: PUT /uploads/sessions/{id}/parts (bounded stream)
    API->>API: Compute SHA-256 + Sniff Magic Bytes
    API->>DB: BEGIN IMMEDIATE -> UPSERT media_blobs + INSERT media_objects
    DB-->>Client: 201 Created (object_id, blob_sha256, sniffed_mime)
```

## Tradeoffs & Non-Goals
- **Deduplicated Blobs Over Per-Object Files**: Requires reference counting and a GC grace window, but eliminates duplicate storage for repeated screenshots and build artifacts.
- **Non-Goal**: Public unauthenticated CDN bucket listing or arbitrary zip-bomb server-side extraction without per-entry byte caps.
