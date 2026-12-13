# 02 Billing, Quota Pool & Two-Phase Ledger Module

## Domain Boundary
Owns subscription plans (`billing_plans`), tenant quota pools (`billing_quota_pools`), two-phase budget reservations (`billing_reservations`), and append-only immutable ledger entries (`billing_ledger_entries`). Exposes atomic reserve/settle/refund primitives so compute and model workers can never overspend a tenant's hard cap.

## Hard Invariants
1. **Integer `micro_usd` Arithmetic Only**: Every monetary amount is stored as exact 64-bit integer `micro_usd` ($1\text{ USD} = 1{,}000{,}000\text{ micro\_usd}$). Floating-point money columns (`REAL`/`FLOAT`) are mechanically forbidden.
2. **Two-Phase Reserve -> Settle / Refund**: Every billable action inserts a `reserved` hold with a `UNIQUE(tenant_id, idempotency_key)` before invoking external work; completion settles exact cost and releases unused hold, or refunds on failure.
3. **Fail-Closed Unknown Settlement**: If external usage settlement times out, the reservation transitions to `unknown_pending` and stays counted against remaining quota until reconciled; retrying under a new ID never resets the cap.
4. **Append-Only Ledger**: Settled entries in `billing_ledger_entries` are never mutated; corrections append compensating `refund` or `adjustment` rows.

## Two-Phase Settlement Flow
```mermaid
sequenceDiagram
    participant Caller as Workflow Control Plane
    participant Billing as Quota Ledger Service
    participant DB as SQLite/SQL Store
    Caller->>Billing: Reserve(tenant_id, idempotency_key, est_micro_usd)
    Billing->>DB: BEGIN IMMEDIATE -> Check pool -> INSERT reservation
    DB-->>Billing: reservation_id (reserved)
    Caller->>Caller: Execute bounded run
    Caller->>Billing: Settle(reservation_id, actual_micro_usd)
    Billing->>DB: UPDATE reservation=settled + INSERT ledger_entry
    DB-->>Caller: Updated pool balance
```

## Tradeoffs & Non-Goals
- **Pre-Authorization Over Post-Hoc Metering**: Slightly higher write latency on dispatch, but guarantees hard spend caps under concurrent workers.
- **Non-Goal**: Card vaulting, tax invoicing, and payment processor webhooks are delegated to Stripe/Lago adapters outside this core ledger.
