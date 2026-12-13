---
id: fullstack-02-thin-adapter-and-external-worker-bridge
title: 外部开源轮子、强宿主执行器与实时源的薄适配契约 (Thin Adapter)
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, python, typescript, cli, mcp]
when_not_to_use: 高度稳定、极简且已内聚在标准库内的基础能力
tags: [thin-adapter, decoupling, external-tools, worker, integration]
code_anchors: [internal/contracts/executor.go, internal/domain/domain.go, docs/core/reuse-catalog.md]
last_verified_commit: e332ce1
provenance: media-autoresearch Thin Adapter 契约 + auto-research-agentarts WorkspaceExecutor 实践
references: [https://martinfowler.com/bliki/AntiCorruptionLayer.html, https://modelcontextprotocol.io/specification, https://docs.github.com/en/rest/search/search]
verified_runs: 1
updated: 2026-12-13
---

# 外部开源轮子、强宿主执行器与实时源的薄适配契约

模型和外部开源工具每半年换一代。把上游源码或私有 SDK 写死在核心业务里，换工具时就是灾难；**所有外部能力一律通过 50–150 行的 Thin Adapter 接入标准中间契约**。

## 1. 薄适配 4 条铁律
1. **绝不魔改上游源码**：外部 CLI/SDK（如 Codex / Claude Code / Playwright / Context7 / `vLLM` / `pyright`）保持原生独立，只用薄适配层把入参翻译成命令或请求、把出参清洗为本仓标准 JSON；
2. **输出结构化中间契约**：适配器只返回稳定的结构化数据（如 `ExecResult{ExitCode, Stdout, Stderr, TimedOut, DurationMS}`），屏蔽上游 CLI 文本格式变化；
3. **显式记录真实来源与降级标记**：如果主推理端点（如本地 32B vLLM）掉线触发了兜底切换（如 Gemini API），适配层必须在返回元数据里强制写明 `fallback_triggered: true` 与 `fallback_model`，供下游统计自动剥离防串账；
4. **可替换接口便于离线单测**：适配器背后必须有最小接口（如 `CommandRunner`、`UserSimulator`），保证核心控制面在无网络、无真实模型、无 Docker 的机器上也能跑满确定性单测。

## 2. 接入外部实时知识源的安全规范
- 外部实时检索（Context7 / 官方 Docs / GitHub Code Search / arXiv）返回内容一律标注 `provenance` 与 `retrieved_at`，视作 `raw` 参考输入，严禁未经本地验证直接写入生产策略或代码主干。

## 验收检查
- 替换底层执行器或模型提供商时，只需新增或切换 1 个 Adapter 文件，核心控制面与验证逻辑 0 行修改。
