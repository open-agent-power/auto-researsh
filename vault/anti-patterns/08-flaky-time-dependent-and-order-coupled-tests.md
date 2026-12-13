---
id: antipattern-08-flaky-time-dependent-and-order-coupled-tests
title: 反模式 · 依赖墙钟 Sleep、固定端口与顺序耦合的脆弱测试
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go, python, typescript, testing, ci]
when_not_to_use: 明确标记为长时稳定性浸泡压测（Soak Test）的独立非门禁套件
tags: [anti-pattern, flaky-tests, determinism, clock, isolation, testing]
code_anchors: [internal/api/server_test.go, internal/store/sqlite_test.go, internal/sweflow/sweflow_test.go]
last_verified_commit: 55eabf8
provenance: Google Testing Flaky Tests 治理 + Go -race/-shuffle 确定性测试规范
references: [https://testing.googleblog.com/2016/05/flaky-tests-at-google-and-how-we.html, https://pkg.go.dev/testing#T.TempDir, https://go.dev/doc/articles/race_detector]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · 依赖墙钟 Sleep、固定端口与顺序耦合的脆弱测试

## 典型失败模式（严禁出现）
1. **用 `time.Sleep` 赌异步完成**：写 `time.Sleep(100 * time.Millisecond)` 等待后台协程落盘，本机空载偶发通过，上 CI 高负载随机失败，严重摧毁团队对红灯的信任。
2. **固定路径、固定端口与真实时钟耦合**：硬编码 `/tmp/test.db`、`:8080`、直接读 `time.Now()` 或依赖 Go `map` 随机迭代顺序，导致并行测试互相抢锁、跨午夜或跨时区莫名崩盘。
3. **测试间隐式顺序耦合**：`TestB` 依赖 `TestA` 写入的全局状态或数据库记录，单独 `-run TestB` 或开启 `-shuffle=on` 立刻失败。

## 正反对照
```go
// BAD: 固定端口 + 共享临时文件 + 盲等 100ms（CI 必随机红）
srv := startServer(":8080", "/tmp/shared.db")
go triggerAsyncJob(srv)
time.Sleep(100 * time.Millisecond)
assertDone(t, srv)

// GOOD: 隔离临时目录 + 随机空闲端口 + 确定性通道/条件等待 + 注入假时钟
dbPath := filepath.Join(t.TempDir(), "state.db")
ts := httptest.NewServer(api.NewHandler(cfgWithClock(fakeClock, dbPath)))
defer ts.Close()
done := make(chan struct{})
go func() { defer close(done); runJob(ctx) }()
select { case <-done: case <-time.After(3 * time.Second): t.Fatal("job timeout") }
```

## 机械验证与拦截
```bash
go test -count=3 -race -shuffle=on ./internal/api/... ./internal/store/... ./internal/sweflow/...
```
- 禁用缓存且打乱顺序连跑 3 轮 100% 全绿，且任意单个用例通过 `-run ^TestName$` 均可独立通过。
