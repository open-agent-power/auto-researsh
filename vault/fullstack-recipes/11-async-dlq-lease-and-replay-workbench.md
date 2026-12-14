---
id: fullstack-11-async-dlq-lease-and-replay-workbench
title: 异步持久化队列、租约心跳与 DLQ 安全重放全栈配方
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, typescript, sqlite, workflow]
when_not_to_use: 毫秒级超低延迟内存消息总线且允许宕机丢消息的场景
tags: [fullstack, async-jobs, dlq, lease, backoff, replay]
code_anchors: [assets/business-modules/07-async-jobs-scheduler-and-dlq/schema.sql, assets/business-modules/07-async-jobs-scheduler-and-dlq/scaffolds/job_queue.go, internal/scheduler/scheduler.go]
last_verified_commit: 45a479a
provenance: River / Asynq 队列租约设计与本仓 07 模块生产级脚手架
references: [https://github.com/riverqueue/river, https://github.com/hibiken/asynq]
verified_runs: 1
updated: 2026-12-14
---

# 异步持久化队列、租约心跳与 DLQ 安全重放全栈配方

长耗时转码、离线评测与 Webhook 重试任务应落入 SQLite WAL 持久化队列，通过租约令牌（`lease_token`）隔离过期工作协程，并在耗尽重试后转入死信队列供幂等重放。

## 落地要点
1. **抢占与心跳分离**：`BEGIN IMMEDIATE` 抢占后签发唯一 `lease_token`；确认完成或退避重排必须校验 `WHERE job_id = ? AND lease_token = ?`。
2. **有限重试 + 指数退避**：严禁无限重试（`MaxAttempts <= 0`），达到上限原子落库 `job_dlq_entries`。
3. **带审计的幂等重放**：前端点击“重放死信任务”携带 `Idempotency-Key`，后端写入 `job_replay_audit` 防止连点重复执行。
