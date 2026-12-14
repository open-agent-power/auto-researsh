---
id: backend-12-sqlite-begin-immediate-and-busy-timeout
title: SQLite WAL 写路径 BEGIN IMMEDIATE 与 busy_timeout 事务规范
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, sqlite, sql, python]
when_not_to_use: 纯内存只读查询或外部 PostgreSQL/MySQL 集群（仍需等价行锁语义）
tags: [sqlite, wal, begin-immediate, busy-timeout, concurrency, transactions]
code_anchors: [internal/store/sqlite.go, assets/business-modules/02-billing-quota-ledger/scaffolds/ledger_service.go, assets/business-modules/07-async-jobs-scheduler-and-dlq/scaffolds/job_queue.go]
last_verified_commit: 45a479a
provenance: SQLite WAL 并发写入实证与 PocketBase/River 事务锁模式
references: [https://www.sqlite.org/wal.html, https://www.sqlite.org/lang_transaction.html]
verified_runs: 1
updated: 2026-12-14
---

# SQLite WAL 写路径 BEGIN IMMEDIATE 与 busy_timeout 事务规范

在 SQLite WAL 模式下，默认 `BEGIN DEFERRED` 会先持共享读锁再在写入时升级写锁；若两个并发事务同时升级，SQLite 会**立即返回 `SQLITE_BUSY` 且不等待 `busy_timeout`**，导致账本扣减或队列抢占随机失败。

## 核心规则
1. **写事务一律 `BEGIN IMMEDIATE`**：所有包含先读后写（余额校验、队列抢占、状态机流转）的写事务必须在获取单连接 `db.Conn(ctx)` 后显式执行 `BEGIN IMMEDIATE`，保证排队等待 `busy_timeout` 而非死锁快败。
2. **连接串行与 `busy_timeout` 前置**：开启 WAL 前设置 `PRAGMA busy_timeout = 5000`，并对写连接池限制 `SetMaxOpenConns(1)` 或使用显式写锁互斥。
3. **成对回滚保护**：使用 `committed := false; defer func() { if !committed { conn.ExecContext(context.Background(), "ROLLBACK") } }()` 确保 panic 或早期返回不泄露锁。
