---
id: backend-02-sqlite-wal-idempotency-and-state-machines
title: SQLite WAL 持久化状态机、幂等账本与乐观锁
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, sqlite, backend]
when_not_to_use: 跨多机高并发分布式写库（需改用 Postgres / 分布式队列）
tags: [sqlite, wal, idempotency, state-machine, checkpoint, concurrency]
code_anchors: [internal/store/sqlite.go, internal/store/store.go]
last_verified_commit: e332ce1
provenance: internal/store SQLite WAL 实战 + media-autoresearch store.py 幂等账本 + Temporal/LangGraph Checkpoint 范式
references: [https://www.sqlite.org/wal.html, https://www.sqlite.org/pragma.html#pragma_busy_timeout, https://stripe.com/blog/idempotency, https://docs.temporal.io/workflows]
verified_runs: 1
updated: 2026-12-13
---

# SQLite WAL 持久化状态机、幂等账本与乐观锁

本地/单机 Agent 控制面最稳的持久化方案是 **零 CGO SQLite（`modernc.org/sqlite` 或 Python 内置 `sqlite3`）+ WAL 模式**，配合幂等账本与显式状态机 Checkpoint，做到断电不丢账、重试不重扣、并发不乱写。

## 1. 必开 SQLite 工程配置
- 每次连接强制执行：
  - `PRAGMA journal_mode=WAL;`（读写不互斥，避免 `SQLITE_BUSY`）；
  - `PRAGMA busy_timeout=5000;`（短锁竞争自动等待）；
  - `PRAGMA foreign_keys=ON;`（外键约束生效）；
- 写入统一走串行事务边界或互斥锁，绝不在事务外做“先查余额 → 再算 → 再写”的非原子更新。

## 2. 写操作幂等 + 乐观锁三件套
1. **必带 `request_id` 幂等键**：所有有副作用的写动作先查 `request_ledger(request_id)`；命中则直接重放原响应（`idempotent_replay: true`），严禁重复扣费或重复派发任务；
2. **乐观锁 `state_version`**：修改共享项目/任务状态时校验 `expected_version == actual_version`，不一致返回 `409 Conflict`，防止并发覆写；
3. **不确定状态先冻结（`RESERVED -> UNKNOWN_PENDING`）**：调用外部模型/API 遇到超时且结果未知时，先冻结该笔预留并保留原 `request_id` 核对，严禁换新 ID 重发导致双倍计费。

## 3. 持久化状态机 Checkpoint
- 每次阶段跃迁（如 `TRIAGE -> CODING -> VERIFYING -> REVIEWING`）写入不可变 Append-only 事件流 + 当前状态快照，支持崩溃断点续跑与按 Checkpoint 哈希回滚。

## 验收检查
```bash
go test -count=1 -race ./internal/store/...
```
- 并发压测下零 `SQLITE_BUSY` 失败、相同 `request_id` 重放零重复副作用、旧版本号写入返回冲突错误。
