---
id: eval-09-human-fixup-diff-distillation-loop
title: Human Fixup Diff 蒸馏与在线快/慢双闭环自进化规范
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [go, python, oks, workflow]
when_not_to_use: 不具备人工审定回流或 git diff 基线的一次性静态脚本
tags: [eval, human-fixup, oks, fast-loop, evolution, telemetry]
code_anchors: [scripts/swe_vault.py, internal/sweflow/evolve.go, internal/oks/oks.go]
last_verified_commit: 45a479a
provenance: Mode-B OKS 知识蒸馏闭环与 Compound Engineering 在线反馈加权
references: [https://arxiv.org/abs/2511.20857, https://git-scm.com/docs/git-diff]
verified_runs: 1
updated: 2026-12-14
---

# Human Fixup Diff 蒸馏与在线快/慢双闭环自进化规范

当人类审定打回 Agent 交付或直接提交修正 commit 时，系统必须在零手工抄写的情况下完成 Mode-B 草稿沉淀与召回权重刷新。

## 双闭环机制
1. **快闭环（秒级生效）**：捕获人类修正 diff（`base..head`）或打回意见，生成带 `reviewer_signoff: null` 与 `overfit_check_passed: false` 的 Mode-B OKS 草稿写入 `kb/oks/drafts/`，同时记录 `runs/asset-telemetry.jsonl` 并在下一轮召回立即降权被归因误导的卡片、加权已采纳卡片。
2. **慢闭环（可审计周期演化）**：串联反思、候选变异与统计检验（`eval_stats.py`），产出人可读的中文成长摘要（本轮学会了什么、淘汰了什么、指标变化），严禁跳过人工签核直接写入已晋升 `wiki/`。
