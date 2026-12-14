---
id: eval-02-semantic-holdout-and-playwright-visual-proof
title: 仓外语义级 Holdout 验证与 Playwright 前后截帧证据卡
asset_type: eval-and-qa
vertical: swe-web
status: verified
applies_to: [typescript, playwright, web, cli, testing]
when_not_to_use: 无外部交互或无用户界面的纯内部算法库（仅跑黑盒 I/O Holdout 即可）
tags: [holdout, playwright, visual-proof, e2e, satisfaction, ux-eval]
code_anchors: [DESIGN.md, docker/node-playwright.Dockerfile]
last_verified_commit: e332ce1
provenance: StrongDM Holdout Scenarios & Satisfaction + Playwright CI Visual Proof-of-Work
references: [https://playwright.dev/docs/locators, https://playwright.dev/docs/screenshots, https://factory.strongdm.ai/]
verified_runs: 1
updated: 2026-12-13
---

# 仓外语义级 Holdout 验证与 Playwright 前后截帧证据卡

当同一个 AI 既写业务代码又写测试时，必然出现 Reward Hacking（表面全绿、实际不能用）。必须用 **仓外隐藏场景 + 语义级 Playwright 截帧** 验出真实体验。

## 1. 仓外 Holdout 防作弊 + 防自身漂移
- **物理隔离**：核心端到端用户验收场景放在编码阶段不可见的目录（如 `$AR_EVAL_SECRETS_DIR`），编码 Agent 无法偷看或篡改断言；
- **语义级选择器（防 UI 轻微改样式就假红）**：
  - 严禁依赖 `.div > span:nth-child(3)` 或脆性类名；
  - 一律使用 `getByTestId("...")`、`getByRole("button", { name: "..." })` 或黑盒 API JSON 契约断言；
- **合法改版同步更新**：当产品需求合法变更导致旧 Holdout 过期时，由独立于编码步骤的测试更新任务同步改写 Holdout 并交人工核对 diff。

## 2. Playwright 改造前后截帧视觉证据
- 对任何面向用户的 Web 改动，CI/验证脚本自动在 `1440×900`（桌面）与 `390×844`（手机）双视口走完主流程，捕获：
  1. 空态、加载态、正常态、报错态关键节点截图；
  2. 控制台 `console.error` / 未捕获异常计数（必须为 `0`）与水平溢出检测（`scrollWidth <= clientWidth`）；
  3. 仅在涉及前端/UI 变更时合成**改造前 vs 改造后关键页面视觉对比图**呈现给人类终审，让用户 60 秒凭肉眼看清 UI 审美与真实体验；纯后端变动不截图，只交付确定性测试与指标结果。

## 验收检查
- 零 `console.error`、双断点零溢出、前后对比截图清晰可读且核心主路径端到端通过。
