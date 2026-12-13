---
id: ui-01-visual-hierarchy-and-anti-slop
title: UI 视觉层次、排版留白与去 AI 塑料味铁律
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, react, vue, web]
when_not_to_use: 纯命令行工具、后台批处理脚本或无视觉界面的纯 API 服务
tags: [ui, visual-hierarchy, typography, colors, anti-slop, design]
code_anchors: [DESIGN.md, frontend/src/styles.css]
last_verified_commit: e332ce1
provenance: DESIGN.md + 现代 Web 排版/材质工程实践 + media-autoresearch DESIGN 沉淀
references: [https://www.w3.org/TR/WCAG22/#contrast-minimum, https://developer.mozilla.org/en-US/docs/Web/CSS/backdrop-filter, https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric]
verified_runs: 1
updated: 2026-12-13
---

# UI 视觉层次、排版留白与去 AI 塑料味铁律

## 核心原则（画布轻、内容实、克制留白）
1. **三层材质严格区分**：
   - **底层画布轻**：柔和冷雾灰（如 `#f4f5f7`），禁止纯白与刺眼高饱和纯黑混贴；点阵仅用于流程/拓扑画布。
   - **内容表面实**：长文阅读区、指标表、表单与图表一律采用纯白实色卡片（`#ffffff`）+ 1px 低对比细描边，绝不把长文本放进半透明毛玻璃里。
   - **导航与抽屉用克制毛玻璃 HUD**：侧栏、顶栏、右侧详情抽屉使用 `rgba(255,255,255,0.68)` + `backdrop-filter: blur(24px) saturate(150%)` + 1px 内高光描边，提供空间悬浮层次。
2. **拒绝“AI 默认塑料味（Anti-Slop）”**：
   - 一票否决默认紫青对角线霓虹渐变（`#7C3AED -> #06B6D4`）、毫无信息量的发光悬浮球、满屏 Emoji 标题与彩色边框彩虹瀑布；
   - 色彩克制：90% 面积由中性灰白承载，语义强调色限 3–4 个低饱和植物学色系（鼠尾草绿=通过/实证、暖沙琥珀=待审/警告、薰衣草紫=工程产物/策略、雾玫瑰红=失败/反模式），且**任何状态必须配明确中文文本标签，禁止仅靠颜色表达**。
3. **排版节奏与信息密度**：
   - 正文字号 `14–16px`，行高 `1.55–1.65`，长文单行宽度控制在 `60–75` 字符（约 `680–760px`）；
   - 严格 4px/8px 间距网格：卡片内边距 `16–24px`，区块间距 `24–32px`，数字指标启用 `font-variant-numeric: tabular-nums` 确保列对齐。

## 正反对照
```css
/* BAD: AI 塑料味 + 难以阅读 */
.hero { background: linear-gradient(135deg, #7c3aed, #06b6d4); color: #fff; }
.card { background: rgba(255,255,255,0.2); backdrop-filter: blur(8px); }

/* GOOD: 轻画布 + 实内容 + 清晰语义与数字对齐 */
:root { --bg-canvas: #f4f5f7; --surface-card: #ffffff; --border-subtle: rgba(15,23,42,0.08); }
.card { background: var(--surface-card); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 20px; }
.metric-value { font-variant-numeric: tabular-nums; font-weight: 600; letter-spacing: -0.02em; }
```

## 验收检查
- 1440×900 桌面与 390×844 手机截帧实看：无紫青霓虹渐变、无长文透底、文本对比度 ≥ 4.5:1、所有状态徽章带文字标签。
