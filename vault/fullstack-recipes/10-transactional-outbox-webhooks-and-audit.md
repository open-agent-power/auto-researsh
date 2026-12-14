---
id: fullstack-10-transactional-outbox-webhooks-and-audit
title: 事务发件箱（Transactional Outbox）、HMAC Webhook 与不可篡改审计链
asset_type: fullstack-recipe
vertical: swe-backend
status: verified
applies_to: [go, sqlite, webhooks, notifications, audit, reliability]
when_not_to_use: 无需可靠投递或无需跨系统回调的单机纯内存脚本
tags: [outbox, webhook, hmac, ssrf, audit-trail, sqlite-wal, idempotency]
code_anchors: [assets/business-modules/04-notifications-audit-and-webhooks/schema.sql, internal/sweflow/modules.go, internal/store/sqlite.go]
last_verified_commit: 21cda65
provenance: Svix / Novu 工程范式 + 本仓幂等账本与安全基线沉淀
references: [https://github.com/svix/svix-webhooks, https://microservices.io/patterns/data/transactional-outbox.html]
verified_runs: 1
updated: 2026-12-14
---

# 事务发件箱、HMAC Webhook 验签与不可篡改审计链

## 核心实践
1. **业务状态与发件箱同事务落盘**：状态更新（如审批通过、任务完成）必须与 `webhook_outbox` / `notif_deliveries` 插入在同一 SQLite WAL 事务内提交，靠 `(tenant_id, idempotency_key)` 唯一约束防重投。
2. **出站安全硬校验**：强制仅允许 `https://`，解析目标 DNS 后阻断回环地址与内网段（`127.0.0.0/8`、`169.254.0.0/16`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`），严禁配置 `InsecureSkipVerify: true`。
3. **死信隔离与 Hash 链审计**：重试耗尽转入 `dead_letter` 避免阻塞健康租户；重要操作追加写入带 `prev_hash` 与 `entry_hash` 的只追加审计表 `sys_audit_trail`。
