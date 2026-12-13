---
id: antipattern-03-prompt-only-governance-and-prose-bloat
title: 反模式 · 纯 Prompt/Skills 治国与条件反射堆文档（违背倒金字塔）
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go, python, typescript, agents]
when_not_to_use: 无法代码化的纯主观审美边界或团队高层产品愿景声明
tags: [anti-pattern, skills, governance, inverted-pyramid, bloat, prompt-drag]
code_anchors: [docs/core/principles.md, cmd/ar/main.go]
last_verified_commit: e332ce1
provenance: OpenHands/Temporal 硬机制实证 + Microsoft Freehand + media-autoresearch 五层倒金字塔
references: [https://ast-grep.github.io/, https://semgrep.dev/docs/, https://github.com/EveryInc/compound-engineering-plugin]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · 纯 Prompt/Skills 治国与条件反射堆文档

## 典型失败模式（严禁出现）
1. **拿 `SKILL.md` 当安全与流程控制面**：在 Markdown 里反复强调“请务必先对齐、绝对不要删测试、不要越界改文件”，但没有任何后端中间件或脚本拦截——长程多轮后模型必然遗忘或合理化绕过；
2. **每次踩坑就往 `AGENTS.md` 追加 10 行警告**：几个月后规则文件膨胀到几千行，新旧规则互相打架，强模型产生严重 Prompt Drag（反而越写越笨、越写越慢）；
3. **用不断重写“宏观架构文档/蓝图”代替跑通最小代码与真实评测**（文档自娱自乐）。

## 正确拦截做法（五层倒金字塔根治）
同类错误踩第 2 次时，按信任优先级从高到低在**最高可行层**根治，文档永远是垫底手段：
1. **Layer 1 · 架构与公共组件**：删掉会被照抄的废代码，抽参数化公共组件；
2. **Layer 2 · 类型与 Schema**：非法状态在编译或解析期直接报错；
3. **Layer 3 · 确定性物理 Linter / 后端硬拦截**：如 `ar check-boundaries`、`scripts/swe_vault.py lint`、状态机工具写锁；
4. **Layer 4 · 行为回归单测**：把历史真坑永久固化进测试集；
5. **Layer 5 · 极简文档（垫底）**：仅写无法代码化的取舍边界，定期删掉代码已覆盖的废话。
