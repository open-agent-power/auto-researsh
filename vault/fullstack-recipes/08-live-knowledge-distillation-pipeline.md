---
id: fullstack-08-live-knowledge-distillation-pipeline
title: 实时外部知识探测、受控蒸馏与双态晋升管线
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [python, go, knowledge, ops, agents]
when_not_to_use: 封闭离线、永不引入外部框架或新版本文档的静态算法工具
tags: [knowledge, distillation, vault, oks, provenance, anti-rot]
code_anchors: [scripts/knowledge_sources.py, scripts/swe_vault.py, internal/oks/oks.go]
last_verified_commit: 55eabf8
provenance: scripts/knowledge_sources.py + scripts/swe_vault.py Mode-B 晋升管线实践
references: [https://docs.github.com/en/rest/search/search, https://info.arxiv.org/help/api/index.html, https://owasp.org/www-project-top-10-for-large-language-model-applications/]
verified_runs: 1
updated: 2026-12-13
---

# 实时外部知识探测、受控蒸馏与双态晋升管线

## 1. 四阶段单向知识治理铁律
1. **单向四阶段晋升（严禁直写生产态）**：`Probe（外部源采集）→ Distill（落盘 status: raw 卡片）→ Verify（lint + 代码锚点 + 实跑/单测验证）→ Promote（升为 verified 或 OKS wiki 签字）`；外部抓回的原文一律按 `untrusted_input` 处理，严禁直接拼接进系统 Prompt 或跳过审核直接发布。
2. **可追溯元数据与边界必填**：每张蒸馏卡必须携带一手权威 `references` URL、`provenance`、`when_not_to_use` 排除条件以及仓库真实存在的 `code_anchors`，防止二手博客过时经验或间接提示注入污染资产库。
3. **确定性除腐与 Mode-B 桥接**：通过 `swe_vault.py lint --check-git-drift` 自动识别锚点代码变更漂移；`sync-oks` 仅将 `verified` 反模式导出到 `kb/oks/drafts/`，最终进入 `wiki/` 必须保留人工审核签字位。

## 正反对照
```bash
# BAD: 把抓回的外部网页全文直接追加到 AGENTS.md 或系统提示词
curl -s https://example.com/blog | tee -a AGENTS.md

# GOOD: 受控探测 → 蒸馏 raw 草案 → 确定性 Schema/漂移校验 → Mode-B 同步草稿
python3 scripts/knowledge_sources.py probe --json
# 蒸馏生成结构化卡片（初始 status: raw，经实测后再升 verified）
python3 scripts/swe_vault.py lint --check-git-drift
python3 scripts/swe_vault.py sync-oks --check
```

## 验收检查
- 运行 `python3 scripts/swe_vault.py lint --check-git-drift` 为 0 错误；验证 `status: raw` 卡片在默认 `swe_vault.py recall` 中严格不泄露进生产召回。
