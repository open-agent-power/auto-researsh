---
id: backend-07-job-queues-backpressure-and-graceful-shutdown
title: 有界任务队列、背压拒载、死信隔离与优雅停机
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend, ops]
when_not_to_use: 纯同步短耗时（<50ms）且无后台异步工作器的单次请求脚本
tags: [queue, backpressure, worker-pool, dlq, graceful-shutdown, concurrency]
code_anchors: [internal/scheduler/scheduler.go, internal/api/server.go, internal/store/sqlite.go]
last_verified_commit: 55eabf8
provenance: Go 优雅停机规范 + AWS Load Shedding 实践 + internal/scheduler 并发调度约束
references: [https://pkg.go.dev/net/http#Server.Shutdown, https://pkg.go.dev/os/signal#NotifyContext, https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/]
verified_runs: 1
updated: 2026-12-13
---

# 有界任务队列、背压拒载、死信隔离与优雅停机

## 1. 异步调度与生命周期铁律
1. **有界队列 + 固定 Worker 池**：严禁每个请求无上限 `go handle(job)`；用固定容量缓冲队列配合固定 Worker 数控并发，队列满立即快速失败返回 `503 Service Unavailable` + `Retry-After` 实施背压拒载。
2. **租约超时与死信隔离（DLQ）**：异步任务领取后绑定 `lease_until` 租约，Worker 崩溃后可被安全重领；超过 `max_attempts` 自动转入 `DEAD_LETTER` 冻结并保留错误摘要，防止毒丸任务无限循环打满算力。
3. **三段式优雅停机**：进程监听 `signal.NotifyContext(SIGINT, SIGTERM)` → 先 `http.Server.Shutdown(drainCtx)` 停接新流量 → 关闭入队通道并 `wg.Wait()` 等在途任务完成或超时落盘 Checkpoint，严禁直接 `os.Exit` 截断写事务。

## 正反对照
```go
// BAD: 无界派生 goroutine，突发流量瞬间 OOM，SIGTERM 直接腰斩在途任务
http.HandleFunc("/dispatch", func(w http.ResponseWriter, r *http.Request) {
    go runHeavyJob(r.Context(), decodeJob(r)) // 请求结束 ctx 立刻被取消
})

// GOOD: 有界入队 + 背压拒载 + 受控停机排空
select {
case pool.queue <- job:
    w.WriteHeader(http.StatusAccepted)
default:
    w.Header().Set("Retry-After", "5")
    http.Error(w, "queue saturated", http.StatusServiceUnavailable)
}
// 主入口: ctx, stop := signal.NotifyContext(bg, syscall.SIGINT, syscall.SIGTERM)
// <-ctx.Done(); _ = srv.Shutdown(drainCtx); close(pool.queue); pool.wg.Wait()
```

## 验收检查
```bash
go test -count=1 -race ./internal/scheduler/...
```
- 压测确认队列满稳定返回 `503` 且内存平坦；发送 `SIGTERM` 时在途任务零数据截断并在排空窗口内退出。
