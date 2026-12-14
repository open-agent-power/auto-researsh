# 07 Async Jobs, Lease Scheduler & DLQ Module

## Domain Boundary
Owns durable SQLite WAL job queues (`job_queues`, `async_jobs`), worker lease heartbeats (`job_lease_heartbeats`), dead-letter quarantine (`job_dlq_entries`), and idempotent DLQ replay audits (`job_replay_audit`).

## Hard Invariants
1. **Atomic Claim via `BEGIN IMMEDIATE`**: Workers claim one eligible `pending` or `retry_wait` job (or reclaim an expired `leased` job where `lease_expires_at <= now`) inside a `BEGIN IMMEDIATE` transaction, stamping a fresh `lease_token`.
2. **Fenced Heartbeat & Ack**: Completing or heartbeating a job requires `WHERE job_id = ? AND lease_token = ?`, preventing stale workers from overwriting a reclaimed execution.
3. **Bounded Exponential Backoff + Jitter -> DLQ**: Retries schedule `run_after = now + min(cap, base * 2^attempt) + jitter`. Once `attempt_count >= max_attempts`, the job atomically transitions to `dead_letter` and writes a `job_dlq_entries` record.
4. **Idempotent Enqueue & Replay**: Duplicate `(tenant_id, queue_name, idempotency_key)` enqueues or `(dlq_id, idempotency_key)` replays return the existing record without double execution.

## Lease & DLQ State Machine
```mermaid
stateDiagram-v2
    [*] --> pending: Enqueue (idempotency_key)
    pending --> leased: BEGIN IMMEDIATE claim + lease_token
    leased --> completed: Ack (lease_token match)
    leased --> retry_wait: Fail & attempt < max_attempts
    retry_wait --> leased: Claim after run_after
    leased --> dead_letter: Fail & attempt >= max_attempts
    dead_letter --> pending: Explicit Replay (audit recorded)
```

## Tradeoffs & Non-Goals
- **SQLite WAL Over External Broker**: Zero external Redis/RabbitMQ dependency with ACID transactional enqueueing alongside domain state; bounded to single-node/moderate throughput.
- **Non-Goal**: Sub-millisecond multi-datacenter fan-out pub/sub.
