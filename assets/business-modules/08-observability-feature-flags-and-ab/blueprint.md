# 08 Observability, Feature Flags, Kill-Switches & A/B Module

## Domain Boundary
Owns progressive rollout flags and emergency kill-switches (`feature_flags`), SHA-256 hashed immutable configuration snapshots (`flag_config_snapshots`), paired A/B experiment definitions (`ab_experiments`), PII-free deduplicated exposure logs (`ab_exposure_logs`), and multi-window SLO error-budget burn alerts (`slo_budget_alerts`).

## Hard Invariants
1. **Kill-Switch Always Overrides Rollout**: When `kill_switch = 1` or `enabled = 0`, evaluation short-circuits to the safe baseline variant in constant time regardless of `rollout_percent` or targeting rules.
2. **Deterministic Sticky Bucketing**: Assignment hashes `(flag_key, tenant_id, subject_id)` with SHA-256/FNV-1a modulo `10_000` basis points — never `math/rand` — guaranteeing identical subjects never flicker across refreshes.
3. **Zero PII in Exposure Logs**: `ab_exposure_logs` stores salted `subject_hash` (`length = 64`), never raw email, phone, or user tokens, with `UNIQUE(experiment_id, tenant_id, subject_hash)` preventing exposure inflation.
4. **Immutable Config Snapshots for Rollback**: Every flag mutation increments `version` and appends a `flag_config_snapshots` row inside `BEGIN IMMEDIATE` so bad rollouts revert to any prior SHA-256 snapshot instantaneously.

## Flag Evaluation & SLO Guard Flow
```mermaid
flowchart LR
    Req[Request Context] --> KS{kill_switch == 1?}
    KS -->|Yes| Off[Serve Safe Baseline]
    KS -->|No| Hash[SHA-256 Bucket 0..9999]
    Hash --> Exp[Log Deduplicated Exposure]
    Exp --> SLO{Error Budget Burn > Threshold?}
    SLO -->|Yes| Trip[Auto-Trip Kill-Switch + Alert]
```

## Tradeoffs & Non-Goals
- **Basis-Point Integer Arithmetic (`bps`)**: Avoids floating-point rounding drift in SLO error-budget remaining and traffic splits.
- **Non-Goal**: Client-side secret rule evaluation; targeting predicates stay server-side so unreleased variants are not leaked to browsers.
