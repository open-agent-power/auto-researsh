---
id: ui-14-geometric-svg-icons-and-no-emoji-chrome
title: 专业按钮禁用 Emoji 与 16px 线性几何 SVG 图标规范
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, ui]
when_not_to_use: 仅在纯终端日志、用户自定义聊天正文或营销博客文章内容中允许出现表情符号
tags: [ui, icons, svg, no-emoji, chrome, design-system]
code_anchors: [assets/ui-references/05-obsidian-pro-dark-studio/blocks/obsidian-studio-stage.html, assets/ui-references/06-editorial-paper-and-craft/blocks/editorial-paper-sheet.html]
last_verified_commit: 45a479a
provenance: Lucide / Linear / Vercel Geist 图标工程规范
references: [https://lucide.dev/, https://vercel.com/geist/introduction, https://developer.mozilla.org/en-US/docs/Web/SVG]
verified_runs: 1
updated: 2026-12-14
---

# 专业按钮禁用 Emoji 与 16px 线性几何 SVG 图标规范

软件工程工作台的按钮、状态徽章与导航项严禁使用彩色系统 Emoji（如 `👍`、`👎`、`↩`、`🚀`），必须统一使用可继承 `currentColor` 的线性几何内联 SVG。

## 核心规则
1. **统一几何尺寸与描边**：所有功能图标固定 `width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"`。
2. **语义可访问性**：纯装饰性图标标记 `aria-hidden="true"` 并配合清晰文字标签；单独图标按钮必须带 `aria-label`。
3. **跨主题自动适配**：依赖 `currentColor` 随 Warm Ivory 亮色与 Obsidian Pro 暗色主题无缝切换，杜绝不同操作系统下 Emoji 渲染错位与廉价感。
