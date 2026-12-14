---
id: antipattern-12-missing-idempotency-key-and-fake-visual-proof
title: 反模式 · 写接口缺失幂等键防重放与无浏览器环境伪造视觉验收通过
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go, typescript, sqlite, eval, workflow]
when_not_to_use: 纯只读查询或明确标注为非副作用的本地计算工具
tags: [anti-pattern, idempotency, visual-proof, anti-theater, sqlite]
code_anchors: [internal/sweflow/engine.go, assets/business-modules/02-billing-quota-ledger/schema.sql, assets/business-modules/07-async-jobs-scheduler-and-dlq/schema.sql]
last_verified_commit: 45a479a
provenance: 支付/任务双写事故复盘与 Auto Research 诚实降级视觉门禁规范
references: [https://stripe.com/docs/api/idempotent_requests, https://playwright.dev/docs/test-snapshots]
verified_runs: 1
updated: 2026-12-14
---

# 反模式 · 写接口缺失幂等键防重放与无浏览器环境伪造视觉验收通过

## 典型失败模式（严禁出现）
1. **写端点无 `Idempotency-Key` 唯一索引**：网络超时重试或前端双击直接导致配额二次扣减、DLQ 任务二次重放或审批重复落库。
2. **缺无头浏览器时生成假截图或写死 `visual_passed: true`**：在未安装 Chromium/Playwright 的 CI 中伪造通过状态，欺骗人类审定人验收白屏或错位页面。

## 正确做法
- 数据库层面建立 `UNIQUE (tenant_id, idempotency_key)` 并在 `BEGIN IMMEDIATE` 内重放原结果；无浏览器时诚实记录 `status: "degraded_static_audit"` 并运行静态 DOM/CSS/Bundle 审计。
