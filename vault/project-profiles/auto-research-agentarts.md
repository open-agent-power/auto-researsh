---
id: profile-auto-research-agentarts
title: 项目宪法档案 · Auto Research (SWE 控制面与演进系统)
asset_type: project-profile
vertical: swe-core
status: verified
applies_to: [go, typescript, python, docker]
when_not_to_use: 仅用于本仓（auto-research-agentarts），其他业务仓库须新建独立 project-profile
tags: [profile, non-goals, boundaries, architecture]
code_anchors: [docs/core/architecture.md, cmd/ar/main.go, internal/api/server.go, frontend/src/r3-console.ts, DESIGN.md]
last_verified_commit: e332ce1
provenance: docs/core/architecture.md v2.1 & DESIGN.md
references: [https://github.com/open-agent-power/auto-researsh, https://go.dev/doc/effective_go]
verified_runs: 1
updated: 2026-12-13
---

# 项目宪法档案 · Auto Research

## 1. 项目定位与挂载垂类
- **定位**：Go 硬控制面（状态机/硬拦截/隔离盲审）+ Web 实时工作台 + Python 双速演进引擎 + 垂类 SWE 手艺资产库。
- **挂载垂类知识库**：`swe-core`、`swe-backend`、`swe-web`。
- **核心技术栈**：Go `1.26`（零 CGO `modernc.org/sqlite`）、TypeScript（`frontend/` + `@antv/x6`）、Python `3.10+`（统计/演进/工具脚本）、强化 Docker（3 共享基础镜像）。

## 2. Explicit Non-Goals（本项目明确不做 —— 一票否决清单）
1. **不再自研底层 Coding Agent Harness / LLM 对话循环**（`agentloop` / `aci` 冻结，编码苦力外包给现成强宿主执行器）。
2. **不建重型多租户 SaaS 登录/权限平台**（本地回环只读默认 + 显式动作开关即可）。
3. **不维护第二套手写运行时前端主题**（统一改 `frontend/` 并构建打包，严禁手改编译产物）。
4. **不将真实 API Key、私有隧道 URL、`$AR_EVAL_SECRETS_DIR` 仓外断言或大体积外部参考仓提交入 Git**。
5. **不在缺少实测数据前展示假指标、假在线徽章或编造演示曲线**（Zero Fake AI Theater）。

## 3. 模块单向依赖边界（机械看门）
- `internal/contracts`、`internal/domain` 零反向依赖（不 import 任何实现包）；
- 执行包（`agentloop` / `aci` / `stopgates` / `scheduler`）禁止 import 评测包（`judge` / `gate` / `evalpack`）；
- 评测包禁止反向 import 执行包；
- `cmd/` 保持极薄，仅做参数解析与依赖装配。

## 4. 人类终审关注焦点（严禁责任转移）
- 人类只看 4 件事：**UI 审美、解决的实际问题、真实数据评测对比、亲自上手体验**；
- 常规技术细节（五态完整性、空值校验、错误边界、兼容性、单测与 `-race`）由系统按挂载的 SWE 手艺卡默认扛起。
