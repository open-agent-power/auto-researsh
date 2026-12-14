---
id: eval-04-playwright-visual-diff-and-contact-sheet
title: Playwright 视觉像素回归、动态掩码与改前/改后对比流水线
asset_type: eval-and-qa
vertical: swe-web
status: verified
applies_to: [typescript, playwright, web, testing]
when_not_to_use: 无浏览器渲染界面的纯 API、后台 Worker 或 CLI 算法库
tags: [playwright, visual-regression, screenshot, contact-sheet, mask, determinism]
code_anchors: [docker/node-playwright.Dockerfile, DESIGN.md, frontend/package.json]
last_verified_commit: 55eabf8
provenance: Playwright Visual Comparisons 官方规范 + docker/node-playwright.Dockerfile 固定环境
references: [https://playwright.dev/docs/test-snapshots, https://playwright.dev/docs/api/class-pageassertions, https://playwright.dev/docs/screenshots]
verified_runs: 1
updated: 2026-12-13
---

# Playwright 视觉像素回归、动态掩码与改前/改后对比流水线

视觉测试最常见的两种废片：一种是没锁字体/时间/动画导致每次 CI 随机假红；另一种是把 `maxDiffPixelRatio` 放宽到 `0.2` 把真错位全放过。

## 核心规则
1. **渲染确定性 4 步消噪**：
   - **同镜像生成与比对**：基线截图与 CI 回归必须跑在同一锁定容器（如 `docker/node-playwright.Dockerfile`），严禁 macOS 存基线、Linux 跑比对造成字体抗锯齿漂移；
   - **冻结时间、字体与动画**：截帧前用 `page.clock.setFixedTime(...)` 固定时间戳、等待 `document.fonts.ready`，断言固定开启 `animations: "disabled"` 与 `caret: "hide"`；
   - **精准掩码而非放宽阈值**：对真实时钟、随机 Run ID 或流式曲线用 `mask: [page.getByTestId("live-ts")]` 遮罩；严格收敛 `maxDiffPixelRatio <= 0.005`（0.5%）与 `threshold: 0.2`。
2. **双视口多状态 Before/After 视觉对比（仅 UI 变动触发）**：
   - 仅当修改涉及前端/UI 时，在 `1440×900` 与 `390×844` 采集「总览 / 空态 / 报错态 / 交互抽屉」关键状态，生成改前 vs 改后对比截图落盘 `runs/`；纯后端或脚本任务跳过视觉截图；
   - 机械断言全流程 `console.error === 0`、未捕获 `pageerror === 0` 且 `document.documentElement.scrollWidth <= window.innerWidth`。

## 正反对照
```ts
// BAD: 盲等 sleep + 放宽到 20% 掩盖真排版错位
await page.waitForTimeout(1000);
await expect(page).toHaveScreenshot("home.png", { maxDiffPixelRatio: 0.2 });

// GOOD: 锁时钟与字体 + 禁动画 + 精准 mask 动态区 + 零溢出机械检查
await page.clock.setFixedTime(new Date("2026-12-13T12:00:00Z"));
await page.evaluate(() => document.fonts.ready);
const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
expect(overflow).toBe(false);
await expect(page).toHaveScreenshot("overview-1440.png", {
  animations: "disabled", caret: "hide", maxDiffPixelRatio: 0.005,
  mask: [page.getByTestId("run-timestamp"), page.getByTestId("live-trace-id")],
});
```

## 验收检查
- 固定 Playwright 镜像连续跑 3 次视觉回归（`pass^3`）零假红；故意偏移关键元素 `6px` 或引入横向溢出时测试 100% 拦截，并输出带前后对比的 Contact Sheet 图像。
