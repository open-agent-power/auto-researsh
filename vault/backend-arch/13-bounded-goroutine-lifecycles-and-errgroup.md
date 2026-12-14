---
id: backend-13-bounded-goroutine-lifecycles-and-errgroup
title: 防 Goroutine 泄露：Context 取消传播、超时边界与 WaitGroup 回收
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, concurrency, backend]
when_not_to_use: 进程级主事件循环（仍须响应根 SIGTERM context 并在关停前 Wait 完成）
tags: [go, goroutine, context, errgroup, leak-prevention, graceful-shutdown]
code_anchors: [internal/sweflow/engine.go, internal/api/server.go, internal/scheduler/scheduler.go]
last_verified_commit: 45a479a
provenance: Go `-race` 并发压测与 Uber Go Style Guide Goroutine 生命周期准则
references: [https://pkg.go.dev/golang.org/x/sync/errgroup, https://go.dev/doc/effective_go#concurrency]
verified_runs: 1
updated: 2026-12-14
---

# 防 Goroutine 泄露：Context 取消传播、超时边界与 WaitGroup 回收

未绑定 `context.Context` 或无缓冲通道退出保护的后台 `go func()` 会在请求取消、测试结束或超时时永久驻留，引发内存膨胀与 `-race` 竞态崩溃。

## 核心规则
1. **谁启动谁负责回收**：禁止脱离调用方生命周期的“发射后不管”裸协程；使用 `sync.WaitGroup` 或 `errgroup.WithContext(ctx)` 等待全部子协程退出后再返回。
2. **带缓冲结果通道 + `select <-ctx.Done()`**：向结果通道发送数据时必须包含 `case <-ctx.Done(): return`，防止接收方提前超时后发送协程永久阻塞。
3. **轮询必须支持取消**：后台 worker 禁止 `for { time.Sleep(...) }`，改用 `ticker := time.NewTicker(...)` 并在 `select` 中监听 `<-ctx.Done()`。
