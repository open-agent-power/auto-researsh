---
id: eval-01-behavior-first-tdd-and-anti-brittle-tests
title: 外部行为优先测试（Behavior-First TDD）与零退化回归
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [go, python, typescript, testing]
when_not_to_use: 纯文档排版或无逻辑代码的静态文本修改
tags: [tdd, testing, regression, race, behavioral-tests]
code_anchors: [internal/domain/domain_test.go, internal/api/server_test.go]
last_verified_commit: e332ce1
provenance: Anthropic Agent Evals 2026 + media-autoresearch verify-and-evolve TDD 规范
references: [https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents, https://testing.googleblog.com/2013/08/testing-on-toilet-test-behavior-not.html, https://go.dev/doc/articles/race_detector]
verified_runs: 1
updated: 2026-12-13
---

# 外部行为优先测试与零退化回归

“编译通过、单测全绿”不等于软件没 Bug——如果测试只测了私有函数或自欺欺人的 Mock，重构一行代码测试就全红，或者真实用户一用就崩。

## 1. 行为优先测试 4 条铁律
1. **只测外部可观测行为（公共边界接缝）**：测试输入 CLI 参数 / HTTP 请求 / 公共接口，断言真实返回值、状态变更、落盘文件或退出码；**禁止针对内部私有辅助函数写脆性断言**。
2. **Red → Green 复现驱动**：修 Bug 时必须先写出在当前代码上**因预期原因跑红**的最小复现测试，再改生产代码跑绿，防止“没复现出来就宣称修好了”。
3. **区分 Capability（能力集）与 Regression（回归集）**：
   - 能力集允许早期低通过率，用来拉高上限；
   - 回归集覆盖历史已解决的真实痛点，**合入前必须 100% 零退化（一票否决）**。
4. **Go 后端必跑 `-race`**：并发包修改必须执行 `go test -count=1 -race`（`-count=1` 禁用缓存假绿）。

## 2. 真实痛点永久封口（Production-to-Eval）
- 每修完 1 个真实用户报错、Issue 或人类手改的 `Human Fixup Diff`，必须将其沉淀为 **1 条永久回归测试**，确保同一个坑永远只踩一次。

## 验收检查
- 删除目标修复代码后，对应新增回归测试必须立即跑红；恢复修复后全量回归与 `-race` 100% 绿灯。
