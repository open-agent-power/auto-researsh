---
id: backend-14-idempotency-keys-and-replay-ledger
title: 写接口幂等键（Idempotency-Key）与重放一致性账本规范
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, typescript, sql, sqlite]
when_not_to_use: 纯幂等 GET 查询或静态只读资源读取
tags: [idempotency, retry, ledger, sqlite, api-contract]
code_anchors: [assets/business-modules/02-billing-quota-ledger/schema.sql, assets/business-modules/07-async-jobs-scheduler-and-dlq/schema.sql, assets/business-modules/03-workflow-control-plane/schema.sql]
last_verified_commit: 45a479a
provenance: Stripe Idempotency-Key 设计 + 本仓两阶段账本/任务重放契约
references: [https://stripe.com/docs/api/idempotent_requests, https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/]
verified_runs: 1
updated: 2026-12-14
---

# 写接口幂等键（Idempotency-Key）与重放一致性账本规范

所有产生副作用的写操作（扣费预留、任务入队、人工审批、DLQ 重放、文件会话创建）必须强制校验租户隔离的幂等键，保证网络重试绝不造成重复扣款或双次执行。

## 核心规则
1. **数据库层强制唯一约束**：表结构必须包含 `UNIQUE (tenant_id, idempotency_key)`（或联合范围键），绝不依赖内存 Map 判重。
2. **事务内先查后写**：在 `BEGIN IMMEDIATE` 内先按 `(tenant_id, idempotency_key)` 查出历史结果并原样返回，拒绝“先执行外部调用再写库”。
3. **跨荷载冲突保护**：对请求体计算规范摘要；若同一幂等键携带不同参数重放，必须返回 `409 Conflict` / `422 Unprocessable Entity` 而非静默复用旧结果。
