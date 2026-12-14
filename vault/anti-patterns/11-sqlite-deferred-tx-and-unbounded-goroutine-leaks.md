---
id: antipattern-11-sqlite-deferred-tx-and-unbounded-goroutine-leaks
title: 反模式 · SQLite 延迟事务写竞态与无上下文超时控制的裸 Goroutine 泄露
asset_type: anti-pattern
vertical: swe-backend
status: verified
applies_to: [go, sqlite, concurrency]
when_not_to_use: 只读查询或由调用方显式持有单一串行事务锁的场景
tags: [anti-pattern, sqlite, begin-immediate, goroutine, leak, race]
code_anchors: [internal/store/sqlite.go, assets/business-modules/02-billing-quota-ledger/scaffolds/ledger_service.go, assets/business-modules/07-async-jobs-scheduler-and-dlq/scaffolds/job_queue.go]
last_verified_commit: 45a479a
provenance: Go `-race` 压测与 SQLite WAL 并发 `SQLITE_BUSY` 故障复盘
references: [https://www.sqlite.org/wal.html, https://pkg.go.dev/golang.org/x/sync/errgroup]
verified_runs: 1
updated: 2026-12-14
---

# 反模式 · SQLite 延迟事务写竞态与无上下文超时控制的裸 Goroutine 泄露

## 典型失败模式（严禁出现）
1. **用 `db.Begin()`（默认 DEFERRED）做先读后写**：在 SQLite WAL 并发下，两个事务同时从读锁升级写锁会直接触发 `SQLITE_BUSY` 失败，完全绕过 `busy_timeout`。
2. **写协程不传入 `ctx` 与取消信号**：使用裸 `go func() { for { time.Sleep(...) } }()` 或向无缓冲通道盲写，一旦超时退出便永久泄露协程并导致 `-race` 测试挂死。

## 正确做法
- 写事务通过 `conn.ExecContext(ctx, "BEGIN IMMEDIATE")` 起手；后台协程绑定 `ctx.Done()`、`sync.WaitGroup` 或 `errgroup.WithContext`。
