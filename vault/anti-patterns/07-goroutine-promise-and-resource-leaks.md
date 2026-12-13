---
id: antipattern-07-goroutine-promise-and-resource-leaks
title: 反模式 · Goroutine/Promise 泄漏与连接句柄未释放
asset_type: anti-pattern
vertical: swe-backend
status: verified
applies_to: [go, typescript, python, backend, concurrency]
when_not_to_use: 执行完毕即刻退出且不驻留长循环的一次性短命 CLI 脚本
tags: [anti-pattern, goroutine-leak, resource-leak, defer, context, promise, concurrency]
code_anchors: [internal/proxy/egress.go, internal/sandbox/docker.go, internal/api/server.go]
last_verified_commit: 55eabf8
provenance: Go 并发泄漏排坑实录 + HTTP/SQL/EventSource 资源关闭规范
references: [https://go.dev/doc/effective_go#concurrency, https://pkg.go.dev/net/http#Client.Do, https://developer.mozilla.org/en-US/docs/Web/API/AbortController]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · Goroutine/Promise 泄漏与连接句柄未释放

## 典型失败模式（严禁出现）
1. **孤儿 Goroutine 永久阻塞**：后台 goroutine 向无缓冲 channel 写回结果，而调用方因超时或提前返回不再读取，导致 goroutine 与其闭包内存永久泄漏。
2. **忘记关闭 I/O 句柄与定时器**：忽略 `resp.Body.Close()`、`rows.Close()`、`file.Close()`、`ticker.Stop()` 或 `cancel()`，连接池与文件描述符（FD）在数小时内耗尽报 `too many open files`。
3. **悬浮 Promise 与未注销前端订阅**：路由切换或组件卸载时不取消 `AbortController`、`EventSource` 与 `setInterval`，幽灵回调持续发请求并覆盖新页面状态。

## 正反对照
```go
// BAD: 超时返回后子协程死锁在 ch <- res，且 resp.Body 未关闭导致连接泄漏
ch := make(chan []byte)
go func() {
    resp, _ := client.Get(url)
    b, _ := io.ReadAll(resp.Body)
    ch <- b // 若外层已超时，此处永久阻塞
}()

// GOOD: 缓冲通道 + ctx.Done() 退出分支 + defer 立即关闭句柄
ch := make(chan []byte, 1)
go func() {
    req, _ := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
    resp, err := client.Do(req)
    if err != nil { return }
    defer resp.Body.Close()
    b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
    select { case ch <- b: case <-ctx.Done(): }
}()
```

## 机械验证与拦截
- 运行 `go vet ./...` 捕获 `lostcancel` / 未关句柄，并在关键并发测试中结合 `go test -count=1 -race` 校验测试结束后 `runtime.NumGoroutine()` 回落至基线。
