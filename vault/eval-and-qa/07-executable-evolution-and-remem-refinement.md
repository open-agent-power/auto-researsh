---
id: eval-07-executable-evolution-and-remem-refinement
title: 可执行验证演化、ReMem 记忆提纯与测试协同进化（DGM × Evo-Memory × ReVeal）
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [python, go, eval, evolution, agents]
when_not_to_use: 仅跑单次无状态问答而不跨轮累积记忆或配方改动的场景
tags: [dgm, evo-memory, remem, reveal, self-evolution, executable-verification]
code_anchors: [workers/python/evolve_recipe.py, workers/python/reflect_gepa_sim.py, internal/sweflow/evolve.go]
last_verified_commit: 21cda65
provenance: Darwin Gödel Machine (ICLR 2026) + Evo-Memory/ReMem (DeepMind 2025) + ReVeal (2026) + Self-Evolving Coding Agents Survey (arXiv:2608.03392)
references: [https://arxiv.org/abs/2505.22954, https://arxiv.org/abs/2511.20857, https://arxiv.org/abs/2608.03392]
verified_runs: 1
updated: 2026-12-14
---

# 可执行验证演化、ReMem 记忆提纯与测试协同进化

综合 2025–2026 前沿自进化代码智能体文献，一条**真正有效而非空转自嗨**的自进化闭环必须同时守住三条铁律：

## 1. 三条演化铁律（arXiv:2608.03392 × DGM）
1. **基于真实执行轨迹生成变更**：不凭空改规则，必须读取真实运行的 `trace.jsonl`、`task_trial.json` 与人工打回意见。
2. **只认真实可执行验收，拒认纸面估算分（DGM 原则）**：配方或工作流变异后的先验启发分仅作探索排序（Explorer Prior），**绝不能替代真实隔离 Worktree 跑完门禁与体验回归后的实测胜出**。
3. **持久化写入下一轮起点（ReMem `Think -> Act -> Memory Refine`）**：每轮运行结束不仅追加新卡片，更主动剪枝冗余卡、抑制被否决的坑卡、强化通过验证的偏好，防止记忆越积越脏。

## 2. 生成与验证协同进化（ReVeal 原则）
- 每捕获一次人工体验打回或线上缺陷，除沉淀避坑指南外，同步将其转化为 `acceptance_matrix` / 回归单测防线，从物理门禁上保证同一问题不再重演。
