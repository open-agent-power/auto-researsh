---
id: ui-15-dual-studio-theme-warm-ivory-and-obsidian
title: Warm Ivory 与 Obsidian Pro 双工作室主题 Token 契约
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, ui]
when_not_to_use: 纯服务端 CLI 或无前端界面的数据流水线
tags: [ui, theme, dark-mode, w3c-tokens, obsidian, editorial-paper]
code_anchors: [assets/ui-references/05-obsidian-pro-dark-studio/tokens.json, assets/ui-references/06-editorial-paper-and-craft/tokens.json, scripts/swe_vault.py]
last_verified_commit: 45a479a
provenance: W3C Design Tokens Format + Linear/Stripe 双工作台主题实证
references: [https://tr.designtokens.org/format/, https://www.w3.org/TR/WCAG22/, https://linear.app/]
verified_runs: 1
updated: 2026-12-14
---

# Warm Ivory 与 Obsidian Pro 双工作室主题 Token 契约

工作台默认提供温暖编辑感亮色（Warm Ivory `#F8F7F4` 画布 + `#FFFFFF` 主面 + `#111827` 锐利字墨），并支持一键切换精密暗色（Obsidian Pro `[data-theme="dark"]`，`#0B0C0F` 画布 + `#13151A` 表面 + 极细高亮发丝线），持久化至 `localStorage`。

## 实施要求
1. **单源 Token 冻结**：所有主题色板通过 `tokens.json` 定义并由 `swe_vault.py freeze-ui` 编译为 CSS 变量，禁止在组件样式中硬编码散落十六进制颜色或 `#7C3AED`。
2. **暗色不发光原则**：Obsidian 暗色依赖表面明度阶梯（`#0B0C0F -> #13151A -> #1B1E26`）与 `1px` 低对比发丝线建立层次，严禁大面积高饱和霓虹渐变与重投影。
3. **显式属性过渡**：主题切换仅过渡 `background-color`、`color`、`border-color`，严禁 `transition: all`。
