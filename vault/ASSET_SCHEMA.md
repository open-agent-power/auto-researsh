---
id: swe-asset-schema-v1
title: 软件工程手艺资产库规范与防腐契约 (SWE Asset Schema)
asset_type: project-profile
vertical: swe-core
status: verified
applies_to: [go, typescript, python, web, cli]
when_not_to_use: 不适用于纯非软件类创意文本或一次性临时草稿
tags: [schema, oks, governance, code-anchors, anti-rot]
code_anchors: [scripts/swe_vault.py, docs/core/architecture.md]
last_verified_commit: e332ce1
provenance: docs/core/architecture.md v2.1 + media-autoresearch ASSET_SCHEMA 范式
references: [https://docs.oasis-open.org/, https://ast-grep.github.io/, https://semgrep.dev/docs/]
verified_runs: 1
updated: 2026-12-13
---

# 软件工程手艺资产库规范（`vault/`）

本目录是 **Auto Research 软件工程核心手艺资产库**，采用人类可读 Markdown 卡片 + 确定性工具 [`scripts/swe_vault.py`](../scripts/swe_vault.py) 治理，与 `kb/oks/` 保持单向可核验桥接。

## 1. 目录分工（5 组核心手艺 + 项目宪法档案）

| 目录 | `asset_type` | 适用垂类 (`vertical`) | 核心用途 |
| :--- | :--- | :--- | :--- |
| `project-profiles/` | `project-profile` | `swe-core` | 单项目宪法：技术栈、挂载垂类、`Explicit Non-Goals` 与模块边界 |
| `ui-craft/` | `ui-craft` | `swe-web` | UI 视觉层次、去 AI 塑料味、五态交互、克制数据看板与响应式手艺 |
| `backend-arch/` | `backend-arch` | `swe-backend` | 单向依赖、SQLite WAL/幂等状态机、显式错误与并发安全 |
| `fullstack-recipes/` | `fullstack-recipe` | `swe-core` | REST/SSE 契约演进、外部执行器/工具 Thin Adapter、强化共享 Docker |
| `eval-and-qa/` | `eval-and-qa` | `swe-core` | 外部行为 TDD、仓外语义级 Holdout + Playwright 截帧、配对 A/B 与 Fixup Diff |
| `anti-patterns/` | `anti-pattern` | `swe-core` | AI 写软件高频致命坑（召回时自动获得 **`1.8x` 优先加权**） |

## 2. 强制 Frontmatter 契约

每张卡片必须携带以下字段，由 `python3 scripts/swe_vault.py lint` 强制校验：

```yaml
id: ui-01-visual-hierarchy-and-anti-slop   # 全库唯一标识
title: 视觉层次、留白与去 AI 塑料味铁律
asset_type: ui-craft                       # project-profile | ui-craft | backend-arch | fullstack-recipe | eval-and-qa | anti-pattern
vertical: swe-web                          # swe-core | swe-web | swe-backend | swe-cli | science
status: verified                           # raw | candidate | verified | deprecated
applies_to: [typescript, css, web]         # 适用技术栈列表
when_not_to_use: 纯命令行工具或无界面后端服务  # 明确排除条件（防跨项目误注入）
tags: [ui, typography, anti-slop]
code_anchors: [DESIGN.md, frontend/src/styles.css]  # 锚定代码路径，路径失效即告警 stale
last_verified_commit: e332ce1
provenance: 实证出处（repo / docs / run / 官方规范）
references: [https://www.w3.org/TR/WCAG22/, https://developer.mozilla.org/en-US/docs/Web/CSS]  # 权威一手参考链接（必填）
verified_runs: 1
updated: 2026-12-13
```

## 3. 生命周期与确定性除腐

1. **`raw`**：外部资料或新蒸馏草稿，**默认不进入生产召回**（除非显式 `--include-raw`）。
2. **`candidate`**：已结构化并附正反样例，待真实项目验证。
3. **`verified`**：已在真实项目/测试中验证有效，参与正常召回。
4. **`deprecated`**：已过时、被新卡替代或连续误导，永久退出主召回。
5. **双铁证除腐**：不采用脆性多卡自动扣分；依赖 **`code_anchors` 路径/变更漂移检测** + **人工打回时显式标记**。

## 4. 常用命令

```bash
python3 scripts/swe_vault.py status
python3 scripts/swe_vault.py lint
python3 scripts/swe_vault.py enforce
python3 scripts/swe_vault.py recall --query "前端 空态 报错" --stack typescript
python3 scripts/swe_vault.py recall --path internal/api/server.go --query "SSE 契约"
python3 scripts/swe_vault.py sync-oks --check
```
