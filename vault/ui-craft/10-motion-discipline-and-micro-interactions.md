---
id: ui-10-motion-discipline-and-micro-interactions
title: 克制动效纪律、合成层性能与微交互反馈手艺
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [css, typescript, react, vue, html, web]
when_not_to_use: 静态打印视图、离线 HTML 报告归档或纯 CLI 输出
tags: [motion, animation, micro-interaction, gpu-compositing, reduced-motion, ux]
code_anchors: [frontend/src/styles.css, docs/archive/legacy-interdisciplinary/design/tokens.css, DESIGN.md]
last_verified_commit: 55eabf8
provenance: web.dev 渲染合成指南 + tokens.css 动效时长令牌 + WCAG 动画降级
references: [https://web.dev/articles/animations-guide, https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion, https://developer.mozilla.org/en-US/docs/Web/CSS/transition]
verified_runs: 1
updated: 2026-12-13
---

# 克制动效纪律、合成层性能与微交互反馈手艺

工程工作台的动效只用于传达**空间因果与即时确认**，绝不是为了“显得高级”而给每个卡片加上慢吞吞的飞入弹跳，或用 `transition: all` 拖垮 60fps 帧率。

## 核心规则
1. **只动画 GPU 合成属性（严禁触发布局重排）**：过渡与关键帧仅限 `transform`、`opacity`（少量 `clip-path`）；**一票否决对 `width`、`height`、`top`、`left`、`margin` 做 CSS transition**，严禁写 `transition: all` 或对全页元素常驻 `will-change: transform`。
2. **克制时长令牌与缓动曲线**：
   - 瞬时反馈（按钮 hover/active、开关切换、徽章高亮）：`100–160ms`（如 `--ar-motion-fast: 140ms`）；
   - 空间转场（抽屉滑入、弹窗显隐、Tab 滑块）：`180–240ms` + 减速缓动 `cubic-bezier(0.2, 0.7, 0.2, 1)`；
   - 禁止大于 `300ms` 的首屏入场表演、过冲弹性晃动或无意义无限脉冲（加载指示器除外）。
3. **随时可打断 + 无障碍归零**：快速连续开关抽屉必须即时反向过渡不排队卡死；强制声明 `@media (prefers-reduced-motion: reduce)` 关闭位移动画与平滑滚动。

## 正反对照
```css
/* BAD: 触发每帧 Layout 重排 + transition: all 失控 + 忽视用户降级偏好 */
.drawer { transition: all 0.55s ease; right: -460px; will-change: all; }
.drawer.open { right: 0; }

/* GOOD: 仅走合成层 transform/opacity + 时长令牌 + reduced-motion 兜底 */
.drawer {
  transform: translate3d(100%, 0, 0); opacity: 0;
  transition: transform var(--ar-motion-standard) var(--ar-motion-ease), opacity var(--ar-motion-fast) linear;
}
.drawer.open { transform: translate3d(0, 0, 0); opacity: 1; }
@media (prefers-reduced-motion: reduce) {
  .drawer { transition: none; transform: none; }
}
```

## 验收检查
- 静态扫描样式表零 `transition: all` 与零 `height`/`top`/`left` 过渡；Playwright `reducedMotion: "reduce"` 模式下抽屉瞬时显隐无位移；开关抽屉录制期间 `CLS = 0` 且无 `> 16.7ms` 掉帧。
