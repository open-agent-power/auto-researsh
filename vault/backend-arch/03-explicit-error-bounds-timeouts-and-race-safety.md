---
id: backend-03-explicit-error-bounds-timeouts-and-race-safety
title: 显式错误边界、超时重试熔断与并发竞态安全
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend]
when_not_to_use: 不适用于无外部 I/O 且单线程的纯计算工具函数
tags: [error-handling, timeout, retry, circuit-breaker, race-safety, secrets]
code_anchors: [internal/sandbox/docker.go, internal/proxy/egress.go, internal/stopgates/stopgates.go]
last_verified_commit: e332ce1
provenance: internal/sandbox & internal/stopgates 工程实践 + docs/lessons/
references: [https://go.dev/doc/articles/race_detector, https://pkg.go.dev/context, https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/]
verified_runs: 1
updated: 2026-12-13
---

# 显式错误边界、超时重试熔断与并发竞态安全

## 1. 显式错误分类，严禁静默吞错
- 区分 **可重试瞬态故障**（网络抖动、HTTP `429 / 502 / 503`、连接超时）与 **确定性硬失败**（参数非法、`400 / 401 / 403`、路径越界、Docker 不可用）；
- **只对可重试故障做有上限的指数退避 + 随机抖动（Exponential Backoff + Jitter）**，绝不对确定性失败死循环重试；
- 运行时依赖缺失（如 `ErrDockerUnavailable`）必须显式失败报错，**严禁静默降级到宿主机直接执行**。

## 2. 上下文超时与熔断硬天花板
- 所有外部 I/O（HTTP、子进程、Docker、文件锁）必须接收 `context.Context` 并绑定显式超时（`WithTimeout`），禁止无超时 `http.DefaultClient` 或裸 `exec.Command`；
- Agent 自愈循环、工具重试与单次任务必须锁死 **最大步数 + 最大费用 + 最大墙钟时长** 三道熔断闸门。

## 3. 并发 `-race` 与密钥隔离铁律
- **`internal/*` 严禁包级可变全局状态**（如 `var globalClient`），避免并发树搜索或测试互串；
- 环境变量只在 `cmd/` 读取并注入 `Config`，业务包深处严禁散落 `os.Getenv`；
- 子进程/容器环境变量使用**白名单 + 敏感 Key 黑名单双重过滤**（严禁把 `OPENAI_API_KEY`、`GEMINI_API_KEY`、`GITHUB_TOKEN`、`AR_EVAL_SECRETS_DIR` 透传进沙盒）；
- 多并发分支构建必须为每个节点隔离独立 `GOCACHE` / `TMPDIR` / `__pycache__`，防止并发编译缓存污染。

## 验收检查
```bash
go test -count=1 -race ./internal/sandbox/... ./internal/proxy/... ./internal/stopgates/...
```
