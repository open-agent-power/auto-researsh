---
id: antipattern-04-over-abstraction-global-state-and-hardcoded-env
title: 反模式 · 无实证过度抽象、全局可变状态与硬编码环境路径
asset_type: anti-pattern
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend]
when_not_to_use: 语言级只读常量定义（如不可变版本字符串、正则预编译常量）
tags: [anti-pattern, over-engineering, global-state, race, hardcoded-paths, env]
code_anchors: [docs/core/principles.md, internal/domain/domain.go, internal/api/server.go]
last_verified_commit: e332ce1
provenance: docs/core/principles.md v2.1 低耦合红线 + Go -race 并发排坑实录
references: [https://12factor.net/config, https://go.dev/doc/articles/race_detector, https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · 无实证过度抽象、全局可变状态与硬编码环境路径

## 典型失败模式（严禁出现）
1. **为假想未来提前套 5 层抽象**：只有 1 种实现却手写 `Factory -> Manager -> Provider -> Strategy -> BaseHandler`，增加阅读与修改成本却无任何实际收益；
2. **包级全局可变状态**：在 `internal/*` 定义 `var defaultStore / var activeClient / var globalCache`，一跑并发树搜索或并行 `go test -race` 立刻出现数据竞态与测试互相污染；
3. **深层散读环境变量与硬编码路径/端口**：在深层业务函数里到处写 `os.Getenv("API_KEY")`、硬编码 `/home/xxx/...` 或写死 `:8080` 端口，换一台机器或并发跑测直接炸掉。

## 正确拦截做法
- **遵守三次法则与奥卡姆减法**：有第 2 个真实实现需求（如 SWE + `scientific-computing` 两个 `DomainPack`）再抽薄接口，绝不无实证套壳；
- **显式依赖注入**：所有配置、环境变量与端口在 `cmd/` 入口统一解析进 `Config` 结构体，逐层通过构造函数注入；
- **路径与端口动态可配**：测试使用 `t.TempDir()` / `tempfile.TemporaryDirectory()` 与随机空闲端口（`:0`），彻底消灭宿主机路径与端口耦合。
