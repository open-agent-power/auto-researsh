---
id: eval-08-visual-regression-and-dom-health-gates
title: 视觉回归门禁与诚实降级 DOM 健康审计规范
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [go, typescript, css, html, playwright]
when_not_to_use: 仅改动纯后端 Go/Python 文件且不触碰前端或静态资源路径的交付轮次
tags: [eval, visual-proof, dom-health, playwright, static-audit, anti-theater]
code_anchors: [internal/sweflow/engine.go, frontend/src/workbench.ts, scripts/swe_vault.py]
last_verified_commit: 45a479a
provenance: Auto Research SWE 视觉证据门禁工程实践与 Playwright DOM 健康检查准则
references: [https://playwright.dev/docs/test-snapshots, https://www.w3.org/TR/WCAG22/]
verified_runs: 1
updated: 2026-12-14
---

# 视觉回归门禁与诚实降级 DOM 健康审计规范

前端或样式文件发生修改时，验收门禁必须采集真实的渲染视觉证据或诚实降级后的静态 DOM/Bundle 审计结果，绝不允许纯靠单元测试绿灯放行白屏界面。

## 核心门禁规则
1. **按改动路径条件触发**：仅当修改清单涉及 `frontend/`、`src/autoresearch/web/` 或 `.css`/`.html`/`.ts` 资产时触发；纯后端任务自动跳过，不阻塞交付。
2. **有浏览器则真截帧**：探测本机 Headless Chromium / Playwright；可用时抓取 `before_proof.png` 与 `after_proof.png` 并记录非空节点数、控制台错误数与水平溢出指标。
3. **无浏览器时诚实降级**：若环境缺失无头浏览器，显式落盘 `status: "degraded_static_audit"` 并对产物执行空白页、致命结构标签与资源引用静态校验，**严禁伪造截图或虚报 `passed` 假象**。
