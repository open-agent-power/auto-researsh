---
id: antipattern-09-engine-hood-leakage-and-metric-theater
title: 反模式 · 把发动机舱内部编号、适配分小数与自测噪音裸露给终端用户
asset_type: anti-pattern
vertical: swe-web
status: verified
applies_to: [typescript, ui, product, agent-ux]
when_not_to_use: 明确标明仅供内部 CI 调试使用的命令行输出或管理员排障日志页
tags: [anti-pattern, ux, progressive-disclosure, attention-alignment, readability]
code_anchors: [frontend/src/workbench.ts, internal/api/server.go]
last_verified_commit: 21cda65
provenance: 人机注意力对齐实证反思 + Lovable/Linear Outcome-First UX 对标
references: [https://www.nngroup.com/articles/progressive-disclosure/, https://linear.app/]
verified_runs: 1
updated: 2026-12-14
---

# 反模式 · 把发动机舱内部编号与指标公式裸露给终端用户

## 典型失败模式（严禁出现）
1. **首屏满眼内部 ID**：把 `swe-auto-e2e-01`、`backend-07-job-queues-...`、`R-SWE-02-DEFECT-REPAIR-g1c1` 直接渲染成页面大标题或核心卡片，非研发用户完全看不懂。
2. **用公式先验分充当成果**：对人直接展示 `0.8255 -> 0.8321` 这类抽象评分而不解释“学会了避开什么错、实际通过率变怎样”，让人产生空转感。
3. **强制用户填专业归因**：打回任务时如果必须勾选某张英文资产卡 ID，非技术人员无法使用；正确做法是允许**只写一句大白话体验意见**，高级归因折叠处理或后台自动关联。

## 正反对照
```text
BAD:  R-SWE-02-DEFECT-REPAIR-g1c1 | fitness 0.8255 -> 0.8321 | swe-vault-enforce [PASS]
GOOD: 本轮共复盘 3 次真实修改，已记住你上次否决的坑点；全部上线防退化检查通过。
      [▸ 查看底层技术细节：代码 Diff、门禁明细与演化数据]
```
