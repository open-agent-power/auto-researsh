---
id: backend-10-rate-limiting-quota-ledger-and-idempotent-billing
title: 令牌桶限流、配额预留账本与幂等计费防重扣
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend, billing]
when_not_to_use: 无外部付费 API/模型调用且无多租户流控需求的本地离线工具
tags: [rate-limit, quota, ledger, billing, idempotency, stopgates]
code_anchors: [internal/stopgates/stopgates.go, internal/store/sqlite.go, internal/proxy/egress.go]
last_verified_commit: 55eabf8
provenance: Stripe 幂等计费范式 + internal/stopgates 预算闸门 + SQLite 预留账本实践
references: [https://stripe.com/blog/idempotency, https://datatracker.ietf.org/doc/html/rfc6585#section-4, https://pkg.go.dev/golang.org/x/time/rate]
verified_runs: 1
updated: 2026-12-13
---

# 令牌桶限流、配额预留账本与幂等计费防重扣

## 1. 限流与计费账本铁律
1. **分层令牌桶限流 + 标准退避头**：按「租户/Key + 高成本路由」双维度执行令牌桶（Token Bucket）限流，超限立即返回 `429 Too Many Requests` 并输出 `Retry-After` 与 `X-RateLimit-Remaining`，防止客户端重试雪崩。
2. **两阶段预留账本（Reserve → Settle / Refund）**：触发模型调用或计费任务前，在同一事务内凭 `idempotency_key` 校验去重并原子预留上限额度；成功后按实耗多退少补，确定失败即释放，网络超时未知态保持 `PENDING_RECONCILE` 待核对，严禁换 Key 重发导致双倍扣费。
3. **金额与配额禁用浮点数**：所有费用、Token 与时长额度统一采用整数最小单位（如 `micro_usd int64`、`tokens int64`），严禁 `float64` 累计造成舍入漂移与账目不平。

## 正反对照
```go
// BAD: 事务外读改写 + float64 扣费 + 无幂等键（并发必超卖、重试必重扣）
bal := store.GetBalanceFloat(tenantID)
if bal >= cost { store.SetBalanceFloat(tenantID, bal-cost) }

// GOOD: 整数微美元 + 幂等键 + 单事务条件扣减防超卖
res, err := tx.ExecContext(ctx, `
  INSERT OR IGNORE INTO quota_ledger(idempotency_key, tenant_id, reserve_micro_usd, status)
  VALUES (?, ?, ?, 'RESERVED')`, reqID, tenantID, maxMicroUSD)
if rows, _ := res.RowsAffected(); rows == 0 { return replayLedger(tx, reqID) }
upd, err := tx.ExecContext(ctx, `
  UPDATE tenant_quotas SET used_micro_usd = used_micro_usd + ?
  WHERE tenant_id = ? AND used_micro_usd + ? <= limit_micro_usd`, maxMicroUSD, tenantID, maxMicroUSD)
```

## 验收检查
- 并发 20 goroutine 争抢同一配额且复用相同 `idempotency_key` 的 `-race` 测试中：零超卖、重放零双扣、账本明细与余额严格守恒。
