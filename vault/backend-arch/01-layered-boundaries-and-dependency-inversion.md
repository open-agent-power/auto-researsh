---
id: backend-01-layered-boundaries-and-dependency-inversion
title: 后端四层单向依赖矩阵与极薄入口装配
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend]
when_not_to_use: 单个不超过 150 行的一次性运维/数据转换脚本
tags: [architecture, boundaries, dependency-inversion, decoupling, go]
code_anchors: [cmd/ar/main.go, internal/contracts/executor.go, internal/domain/domain.go, docs/core/principles.md]
last_verified_commit: e332ce1
provenance: docs/core/principles.md v2.1 + ar check-boundaries 实战沉淀
references: [https://go.dev/doc/modules/layout, https://github.com/sverweij/dependency-cruiser, https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html]
verified_runs: 1
updated: 2026-12-13
---

# 后端四层单向依赖矩阵与极薄入口装配

多轮 AI 迭代最容易造成的架构腐烂是“为了图省事，底层包直接 import 上层实现、评测包直接调用执行包、业务代码全塞进 `main.go`”。用单向依赖矩阵 + 机械检查彻底堵死：

## 1. 四层单向依赖铁律
1. **契约层零反向依赖**：`internal/contracts`、`internal/domain` 仅依赖语言标准库（及彼此间单向基础类型），**严禁 import 任何实现包**（`store` / `sandbox` / `judge` / `gate` / `agentloop` / `api`）。
2. **执行侧隔离评测侧**：执行/调度层严禁 import 裁判/门禁/隐藏题库包，物理防止选手侧偷看断言或绕过盲审。
3. **评测侧不反向调选手包**：`judge` / `gate` / `evalpack` 严禁 import `agentloop` / `aci` / `scheduler`，双侧仅通过 `runs/` 磁盘工件与冻结契约交互。
4. **内核只认接口，具体实现只在 `cmd/` 装配**：业务包只依赖 `contracts.WorkspaceExecutor`、`store.Store`、`domain.DomainPack` 等薄接口；具体实现（如 `NewSWEPack()`、Docker 执行器）仅在 `cmd/` 入口完成装配注入。

## 2. `cmd/` 入口极薄规则
- `cmd/` 仅负责：解析 CLI 参数/环境变量 → 组装 `Config` 结构体 → 注入依赖 → 调用 `internal/` 服务 → 格式化退出码；
- 禁止在 `cmd/` 写核心业务状态机或数据处理循环，避免双线协作争抢同一个 `main.go`。

## 正反对照
```go
// BAD: 执行内核写死具体领域插件且反向依赖具体存储
import "repo/internal/judge"
pack := domain.NewSWEPack() // 写死领域，未来换插件必改内核

// GOOD: 通过构造函数注入接口，零反向依赖
type Runner struct {
    pack domain.DomainPack
    exec contracts.WorkspaceExecutor
}
```

## 机械验证命令
```bash
go run ./cmd/ar check-boundaries
```
