---
id: ui-16-interactive-split-slider-and-lightbox
title: 交互式 Before/After 拉杆对比幕布与灯箱放大规范
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, ui, workbench]
when_not_to_use: 不涉及视觉截图或前后版本画面对比的纯文本表单页
tags: [ui, before-after, split-slider, lightbox, visual-proof, keyboard]
code_anchors: [assets/ui-references/04-outcome-studio-preview/blocks/outcome-compare-card.html, assets/ui-references/05-obsidian-pro-dark-studio/blocks/obsidian-studio-stage.html]
last_verified_commit: 45a479a
provenance: Lovable / Vercel Visual Diff 工作台交付验收模式
references: [https://lovable.dev/, https://developer.mozilla.org/en-US/docs/Web/API/Pointer_events]
verified_runs: 1
updated: 2026-12-14
---

# 交互式 Before/After 拉杆对比幕布与灯箱放大规范

成果验收主画布必须让非技术审定人直观比较改动前后的真实画面差异，同时兼顾精确对齐与全局细看。

## 交互规范
1. **默认拉杆对比幕布（Split-Slider Curtain）**：使用指针拖动（Pointer Events）与标准键盘左右方向键控制 `clip-path: inset(...)` 百分比，避免重排 DOM 尺寸；同时提供“并排对比”一键切换。
2. **点击灯箱放大（Lightbox Zoom）**：点击任意截图打开高对比灯箱视图，按 `Esc` 或点击遮罩即时关闭。
3. **诚实降级展示**：当缺少真实截图（如纯后端任务或无浏览器静态审计）时，显式展示静态结构审计摘要与清晰空态说明，绝不渲染假图片或空白破图。
