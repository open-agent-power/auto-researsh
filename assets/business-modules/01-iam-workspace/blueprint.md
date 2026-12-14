# 01 IAM & Multi-Tenant Workspace Module

## Domain Boundary
Owns principals (`iam_users`), isolated workspaces (`iam_tenants`), scoped RBAC memberships (`iam_memberships`), hashed non-reversible API keys (`iam_api_keys`), and append-only authorization audit logs (`iam_audit_events`). Downstream modules receive verified `(tenant_id, principal_id, role, scopes)` context and never query IAM tables directly.

## Hard Invariants
1. **Tenant Isolation (BOLA/IDOR Defense)**: Every tenant-scoped lookup requires `WHERE tenant_id = ? AND id = ?`; cross-tenant IDs return `404 Not Found` (never leaking existence via `403`).
2. **Non-Reversible Key Storage**: API keys store only `key_prefix` + `key_hash` (SHA-256/Argon2id); plaintext secrets are returned exactly once at creation.
3. **Explicit Algorithm Whitelist**: JWT verification enforces `EdDSA` or `RS256` with `exp`/`iss`/`aud` validation; `none` or unverified parsing is forbidden.
4. **Revocation Monotonicity**: Revoked keys and suspended memberships take effect immediately via `revoked_at` checks before handler dispatch.

## Authorization Sequence
```mermaid
sequenceDiagram
    participant Client
    participant Gateway as Auth Middleware
    participant IAM as IAM Workspace Service
    participant Domain as Downstream Module
    Client->>Gateway: Request + Bearer JWT / API Key + X-Tenant-ID
    Gateway->>IAM: VerifyCredential(token_hash, tenant_id)
    IAM-->>Gateway: PrincipalContext(principal_id, tenant_id, role, scopes)
    Gateway->>Domain: Dispatch(ctx with PrincipalContext)
    Domain-->>Client: Tenant-scoped resource or 404
```

## Tradeoffs & Non-Goals
- **Modular Monolith over External IdP Proxy** (PocketBase `core/db_connect.go` pattern): Keeps membership and API-key checks local in SQLite (`busy_timeout` before `WAL`, `foreign_keys=ON`, `temp_store=MEMORY`, dual read/write connection pools) with sub-millisecond latency; OIDC plugs in via `external_subject`.
- **No Attribute-Based Policy DSL**: Fixed hierarchical workspace roles (`owner`, `admin`, `member`, `viewer`) plus explicit API key scopes avoid opaque permission graphs.
- **Non-Goal**: Billing seat enforcement belongs to `02-billing-quota-ledger`, communicated via domain events.
