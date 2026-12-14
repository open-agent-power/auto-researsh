# 03 Workflow Control Plane Module

## Domain Boundary
Owns task intake & risk-tier triage (`wf_runs`), durable FSM stage checkpoints (`wf_checkpoints`), allowlisted gate proof bundles (`wf_proof_bundles`), human approval / OKS promotion decisions (`wf_approvals`), and monotonic SSE replay streams (`wf_stream_events`). Anchored directly to `internal/sweflow`, `internal/store`, and `internal/api`.

## Hard Invariants
1. **Deterministic Triage & L3 Escalation**: Untrusted authors or edits targeting restricted zones (`.github/workflows/`, `contracts/`, `eval_packs/`, `auth/`, `billing/`) never take L1 Fast Lane and are blocked or escalated to `L3`.
2. **Durable FSM Checkpoints**: Every transition (`INTAKE -> PREFLIGHT -> EXECUTING -> VERIFYING -> DELIVERED | TRIPPED`) commits a checkpoint row before invoking external workers or returning HTTP 200.
3. **Immutable Proof Bundles**: Gate verification results are hashed and persisted before human approval; approval records bind `(run_id, bundle_sha256, reviewer_id, decision)` and cannot bypass failing gates.
4. **Monotonic SSE Replay (`Last-Event-ID`)**: Stream events carry an auto-incrementing `seq_id` scoped by `(tenant_id, run_id)` so reconnecting clients resume cleanly without duplicate state mutations.

## Control Plane Lifecycle
```mermaid
stateDiagram-v2
    [*] --> INTAKE: Submit WorkItem
    INTAKE --> PREFLIGHT: Triage OK
    INTAKE --> TRIPPED: Untrusted / Blocked
    PREFLIGHT --> EXECUTING: Assets + Budget Reserved
    EXECUTING --> VERIFYING: Patch Produced
    VERIFYING --> DELIVERED: Gates Green + Proof Saved
    VERIFYING --> EXECUTING: Bounded Self-Heal Retry
    VERIFYING --> TRIPPED: Retry Cap or Policy Violation
    DELIVERED --> [*]
```

## Tradeoffs & Non-Goals
- **Embedded SQLite WAL + JSON Proof Bundles** (PocketBase PRAGMA hardening): Sets `busy_timeout(10000)` before `WAL`, `journal_size_limit(200MB)`, `foreign_keys(ON)`, `temp_store(MEMORY)`, and `cache_size(-32MB)` on `internal/store/sqlite.go`, keeping single-node Producer-Mode lock-free while preserving Postgres portability.
- **Non-Goal**: Credential issuance belongs to `01-iam-workspace`; monetary reservation accounting belongs to `02-billing-quota-ledger`.
