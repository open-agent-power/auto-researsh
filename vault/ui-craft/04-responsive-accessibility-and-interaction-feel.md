---
id: ui-04-responsive-accessibility-and-interaction-feel
title: 响应式双断点、键盘焦点与交互手感规范
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, react, vue, web]
when_not_to_use: 仅限内网桌面端固定大屏监控且明确声明不支持移动端与键盘操作的场景
tags: [responsive, accessibility, keyboard, focus, ux, interaction]
code_anchors: [DESIGN.md, frontend/src/styles.css]
last_verified_commit: e332ce1
provenance: DESIGN.md 实现验收标准 + WAI-ARIA 工程最佳实践
references: [https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/, https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion, https://playwright.dev/docs/locators#locate-by-test-id]
verified_runs: 1
updated: 2026-12-13
---

# 响应式双断点、键盘焦点与交互手感规范

## 1. 强制双断点验收
- **桌面基线 `1440×900`**：主导航侧栏/顶栏 + 主内容区 + 按需右侧 `420–480px` 详情抽屉，零横向滚动条；
- **手机基线 `390×844`**：侧栏收敛为底部导航或可关闭抽屉，数据表格转为垂直信息卡或局部可控横向滚动容器，触控热区 `>= 44×44px`，按钮不挤压换行错位。

## 2. 键盘、焦点与导航一致性
- **URL 可刷新与前进后退**：每个主视图与详情对象绑定独立 Hash/Route（如 `#/research?run=xxx`），刷新页面不丢当前位置；从详情返回列表自动恢复原筛选条件与滚动焦点；
- **抽屉与弹窗键盘闭环**：打开抽屉时焦点移入抽屉标题/关闭按钮，按 `Escape` 关闭并将焦点精确归还触发按钮；
- **降级尊重**：支持 `@media (prefers-reduced-motion: reduce)` 关闭非必要位移动画；不支持 `backdrop-filter` 时自动降级为高不透明度实色表面，保证文字始终可读。

## 3. 语义化测试锚点（顺手防 Playwright 脆弱）
- 所有核心交互元素（主导航、筛选器、审批按钮、状态徽章、证据卡）强制加稳定语义属性 `data-testid="..."` 与正确原生标签（`<button>` 不用 `<div onclick>`），既提升无障碍体验，又让端到端测试免受 CSS 样式改动波及。

## 验收检查
- Playwright 在 `1440×900` 与 `390×844` 双视口无水平溢出（`scrollWidth <= clientWidth`），Tab/Esc 焦点流完整无死锁。
