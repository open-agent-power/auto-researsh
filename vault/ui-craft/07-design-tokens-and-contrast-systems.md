---
id: ui-07-design-tokens-and-contrast-systems
title: 三层语义设计令牌与 WCAG 对比度防漂移体系
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [css, typescript, html, react, vue, web]
when_not_to_use: 无视觉样式表的纯终端 CLI 或服务端纯文本报表
tags: [design-tokens, css-variables, contrast, wcag, theming, accessibility]
code_anchors: [DESIGN.md, frontend/src/styles.css, docs/archive/legacy-interdisciplinary/design/tokens.css]
last_verified_commit: 55eabf8
provenance: WCAG 2.2 AA 对比度规范 + DESIGN.md 语义色板与 tokens.css 降级约定
references: [https://www.w3.org/TR/WCAG22/#contrast-minimum, https://www.w3.org/TR/WCAG22/#non-text-contrast, https://developer.mozilla.org/en-US/docs/Web/CSS/Using_CSS_custom_properties]
verified_runs: 1
updated: 2026-12-13
---

# 三层语义设计令牌与 WCAG 对比度防漂移体系

直接把 `#6b7280`、`rgba(...)` 散写进各个组件样式表，三次迭代后全站灰阶就会分裂、毛玻璃文字在浅色底上彻底失读，且无法统一适配高对比度模式。

## 核心规则
1. **三层令牌单一真源（Primitive → Semantic → Component）**：
   - 原始色值仅存在于令牌文件（如 `tokens.css`）；业务样式只消费语义变量（`--ar-content-surface`、`--ar-content-text`、`--ar-content-muted`、`--ar-focus-outline`），禁止在业务选择器硬编码魔法 hex。
2. **WCAG 2.2 AA 对比度硬底线**：
   - 正文（`< 18px`）前背景对比度 **`>= 4.5:1`**；大标题（`>= 18px` 粗体 / `>= 24px`）、输入框描边、状态图标与 `:focus-visible` 焦点环 **`>= 3:1`**；
   - 半透明毛玻璃 HUD 必须按最浅/最花背景测算对比度，严禁依赖模糊背景凑可读性。
3. **强制偏好与能力降级**：统一提供 `@media (prefers-contrast: more)`、`@media (prefers-reduced-transparency: reduce)` 与 `@supports not (backdrop-filter: blur(1px))` 实色高对比令牌覆写。

## 正反对照
```css
/* BAD: 散落低对比硬编码灰字 + 无降级兜底 */
.meta-caption { color: #9aa59d; background: rgba(255, 255, 255, 0.35); }
.field-input:focus { outline: none; border-color: #d8e2dc; }

/* GOOD: 消费语义令牌 + 达标焦点环 + 高对比与无模糊降级 */
.meta-caption { color: var(--ar-content-muted); background: var(--ar-content-surface); }
.field-input:focus-visible { outline: var(--ar-focus-outline); outline-offset: var(--ar-focus-offset); }
@media (prefers-contrast: more) {
  :root { --ar-content-text: #16261a; --ar-content-muted: #354732; --ar-hud-surface: #ffffff; }
}
@supports not (backdrop-filter: blur(1px)) { :root { --ar-hud-surface: #ffffff; --ar-hud-filter: none; } }
```

## 验收检查
- 静态扫描新增业务 CSS 零硬编码色值（令牌源除外）；Playwright 注入 `axe-core`（或对比度计算脚本）校验可见文本 `>= 4.5:1`、控件边框与焦点环 `>= 3:1`，`prefers-contrast: more` 下无文字失读。
