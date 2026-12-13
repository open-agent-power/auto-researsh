---
id: ui-03-restrained-data-dashboard-and-proof-cards
title: 克制数据看板与改造前后证据卡设计手艺
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, web]
when_not_to_use: 非数据/评测展示型纯表单或营销落地页
tags: [dashboard, proof-card, before-after, metrics, ux, honesty]
code_anchors: [frontend/src/r3-console.ts, DESIGN.md]
last_verified_commit: e332ce1
provenance: DESIGN.md + media-autoresearch 九宫格验片与工作台实践
references: [https://www.edwardtufte.com/tufte/books_vdqi, https://playwright.dev/docs/screenshots, https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents]
verified_runs: 1
updated: 2026-12-13
---

# 克制数据看板与改造前后证据卡设计手艺

数据看板与成品证据卡服务于**让人在 60 秒内看清真实进展、做出拍板**，绝不是为了堆满炫酷仪表盘装饰。

## 1. 首屏克制铁律
- **首屏硬指标严格控制在 3–5 个**：只放真正驱动决策的数字（如：核心体验通过率、历史零退化状态、返工轮次/平均耗时、边界违规数）；
- **带基线对照，绝不摆孤立数字**：任何指标必须同时展示 **对比基准与变化方向**（例：`通过率 16/16 (+2 vs 上版)`、`单题成本 $0.0016 (-34.9%)`），孤立数字没有决策价值；
- **缺失数据诚实留白**：未采集或未运行的指标显示 `未测 / 暂无数据`，严禁填 `0` 或渲染平滑拟合假曲线。

## 2. 成品证据卡（Proof-of-Work Card）黄金结构
把技术细节折叠到后台视角，面向人只展示 4 块高信噪比证据：
1. **三句人话摘要**：解决了什么痛点、改了哪个体验、明确没碰什么；
2. **四盏状态灯（带中文标签）**：`L1 物理与边界 ✓` · `L2 回归全绿 42/42 ✓` · `L3 体验场景 ✓` · `回滚点 abc1234`；
3. **改造前后实拍对比区**：
   - 前端页面：并排展示 **改造前 vs 改造后关键帧截图 / 九宫格拼图**（标注分辨率 1440×900 与 390×844）；
   - 后端/CLI：并排展示真实输入与改造前后黑盒输出 diff；
4. **双视角折叠开关**：默认折叠代码 diff、工具调用流与底层日志，技术人一键展开详查。

## 验收检查
- 非技术背景用户在 60 秒内不看代码即可准确复述“改了什么、比以前好在哪、是否可合入”；所有展示数字均可溯源至 `runs/` 真实文件。
