---
id: eval-03-paired-ab-eval-and-human-fixup-diff
title: 干净配对 A/B 统计评测、分层 pass^k 与 Human Fixup Diff 捕获
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [python, go, eval, statistics]
when_not_to_use: 单次日常小修（L1 快车道只需确定性门禁，无需跑配对统计）
tags: [ab-test, stats, pass-k, fallback-stripping, fixup-diff, evolution]
code_anchors: [workers/python/eval_stats.py, internal/domain/domain.go, internal/gate/gate.go]
last_verified_commit: e332ce1
provenance: Anthropic Agent Evals (pass@k vs pass^k) + internal/domain FilterFormalTrials + eval_stats.py
references: [https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents, https://www.promptfoo.dev/docs/intro/, https://inspect.aisi.org.uk/]
verified_runs: 1
updated: 2026-12-13
---

# 干净配对 A/B 统计评测、分层 `pass^k` 与隐式反馈捕获

进化与对比实验最怕“自欺欺人的假涨点”——比如把兜底切强模型的试次算进配方战绩，或者拿 3 道题的随机波动宣称全面超越。

## 1. 干净对照 3 条硬规矩
1. **强制剥离污染试次**：凡触发模型兜底切换（`fallback_triggered: true`）或环境基础设施故障（`infra_noise`）的样本，进入正式统计前必须通过 `FilterFormalTrials` 自动剥离，绝不串账；
2. **四维端到端总账**：同一组题配对对比（McNemar / Bootstrap 95% CI），同时算清 **交付通过率 + 回归安全（零回退一票否决）+ 端到端成本耗时 + 复杂度剪枝**；样本 `< 15` 题时诚实标「初步有效（小样本）」。
3. **分层跑 `pass^k`（控成本又不丢稳定性）**：
   - 日常 PR / L1 快车道：跑 `k=1` 确定性门禁（秒级、零额外模型成本）；
   - 核心契约修改、发布基线或晋升主配方：核心路径跑 **`pass^3`（连续 3 次全过才算稳定）**，不用“跑 5 次蒙对 1 次”的 `pass@5` 冒充生产可靠性。

## 2. 零摩擦捕获隐式人工反馈（`Human Fixup Diff`）
- 人类忙起来不会每次都填反馈表；当 PR 在合并前出现**人类亲手追加的修改 Commit**时，自动提取 `git diff <agent_final_commit>..<merged_commit>`；
- 这段差值就是最高信噪比的真实负面体验信号，自动转为 4 类归因记录（`intent_gap` / `tool_friction` / `model_reasoning` / `infra_noise`）与新回归用例草稿。

## 验收检查
- 统计报告明确列明剥离样本数、`fallback_triggered` 计数、p 值或样本量声明；所有进化升版有配对正收益且零回归。
