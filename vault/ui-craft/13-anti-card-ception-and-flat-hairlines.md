---
id: ui-13-anti-card-ception-and-flat-hairlines
title: 防卡片嵌套（Anti-Card-Ception）与 1px 发丝线层级纪律
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, ui, workbench]
when_not_to_use: 仅适用于非视觉的纯 CLI 或 JSON API 后端模块
tags: [ui, layout, anti-card-ception, hairline, whitespace, studio]
code_anchors: [DESIGN.md, assets/ui-references/06-editorial-paper-and-craft/preset.json, frontend/src/styles.css]
last_verified_commit: 45a479a
provenance: Linear / Stripe / Craft Studio 视觉去噪规范与本仓工作台重构实证
references: [https://linear.app/, https://stripe.com/, https://www.craft.do/]
verified_runs: 1
updated: 2026-12-14
---

# 防卡片嵌套（Anti-Card-Ception）与 1px 发丝线层级纪律

禁止在页面中使用“外层大白卡包中卡、再包内层小圆角框”的三层及以上嵌套结构（Card-ception），以免边框噪声吞噬主成果画布。

## 核心规则
1. **最多一层显式卡片容器**：主工作台只允许存在 1 层清晰的表面容器（如主成果画布或独立模块卡），内部区块改用 `border-top: 1px solid var(--border-hairline)`、微弱层级底色（`--bg-subtle`）与慷慨留白（`16px`/`24px`）分隔。
2. **禁止双侧重复导航与大面积 KPI 占位**：顶部状态压缩为单行 `40px` 紧凑状态带，左侧栏固定为窄导航，不重复渲染右侧任务队列。
3. **主画布占宽比 >= 68%**：验收对比画布始终作为视觉中心，次级技术信息折叠进单层 `<details>`。
