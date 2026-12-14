---
id: eval-10-paired-mcnemar-and-hard-negative-benchmarks
title: 配对 McNemar 检验与跨栈难负例防污染基准规范
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [python, go, eval]
when_not_to_use: 非统计学对比的单次冒烟健康检查
tags: [eval, mcnemar, bootstrap, hard-negatives, benchmark, recall]
code_anchors: [workers/python/eval_stats.py, scripts/swe_vault.py, tests/test_swe_vault.py]
last_verified_commit: 45a479a
provenance: Exp-1 / Exp-3 零付费 API 确定性自进化评测基准设计
references: [https://en.wikipedia.org/wiki/McNemar%27s_test, https://arxiv.org/abs/2511.20857]
verified_runs: 1
updated: 2026-12-14
---

# 配对 McNemar 检验与跨栈难负例防污染基准规范

软件工程知识库与门禁系统的收益不能靠口号自证，必须通过零外部付费 API 的确定性配对统计基准与难负例隔离基准持续回归验证。

## 两类核心基准
1. **Exp-1（配对缺陷拦截对比）**：在同一批代表性真实工程缺陷样本上对比“无 Vault 裸基线”与“启用 SWE Vault + Enforcer 门禁”，直接调用 `eval_stats.py` 计算精确 McNemar `p` 值与 Bootstrap 95% 置信区间。
2. **Exp-3（防污染与误召回门禁）**：构造 30+ 跨技术栈难负例查询（如在 `stack=go` 下询问 CSS 排版/React 状态），验证误召回率 `<= 5%`、断锚检测 100% 拦截以及被打回卡片 100% 降权退出主召回。
