---
id: ui-12-outcome-first-progressive-disclosure
title: 成果体验优先与技术细节渐进式披露（Outcome-First Progressive Disclosure）
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, css, html, ui, workbench]
when_not_to_use: 仅给基础设施工程师使用的终端级实时日志 tail 控制台
tags: [ui, progressive-disclosure, outcome-first, attention-alignment, ux]
code_anchors: [frontend/src/workbench.ts, frontend/src/styles.css, assets/ui-references/04-outcome-studio-preview/preset.json]
last_verified_commit: 21cda65
provenance: Lovable / Vercel v0 / Linear Reviews 产品交互实践与人类注意力对齐规范
references: [https://lovable.dev/, https://linear.app/, https://developer.apple.com/design/human-interface-guidelines/]
verified_runs: 1
updated: 2026-12-14
---

# 成果体验优先与技术细节渐进式披露

人的第一眼注意力只属于**「这次改出了什么成果」**和**「体验到底顺不顺手」**，绝不属于引擎舱里的内部运行编号、英文门禁标识符或配方适应度小数。

## 1. 仪表盘 vs 发动机舱分层铁律
1. **首屏只呈现人能直接判断的 4 类信息**：
   - 中文自然语言成果标题与解决的问题；
   - **改前 vs 改后真实截图对比**（或直接可打开体验的入口）；
   - 一句话中文体检结论（如 `已通过全部 5 项上线防退化检查`）；
   - 极简人类表态按钮（`满意，采用` / `体验不行，说一句原因` / `回退上一版`）。
2. **所有工程细节默认折叠进 `<details>`**：代码 Diff、内部门禁名称、`run_id`、适应度数值与 JSON 调试包一律放在默认折叠的技术详情层中，工程排查时再展开，平时绝不污染首屏视觉。
3. **禁止对用户裸露内部标识符**：显示卡片名称或成长收益时，优先翻译成中文标题与业务影响说明。
