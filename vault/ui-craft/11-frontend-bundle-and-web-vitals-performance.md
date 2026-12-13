---
id: ui-11-frontend-bundle-and-web-vitals-performance
title: 前端产物体积预算、Web Vitals 门禁与零动态求值防线
asset_type: ui-craft
vertical: swe-web
status: verified
applies_to: [typescript, javascript, css, html, web]
when_not_to_use: 纯后端服务或无浏览器打包产物的命令行工具
tags: [performance, bundle-size, web-vitals, lcp, cls, inp, esbuild]
code_anchors: [frontend/build.mjs, frontend/package.json, frontend/index.html]
last_verified_commit: 55eabf8
provenance: web.dev Core Web Vitals 标准 + frontend/build.mjs metafile 体积与安全审计实践
references: [https://web.dev/articles/vitals, https://web.dev/articles/optimize-inp, https://esbuild.github.io/api/#metafile]
verified_runs: 1
updated: 2026-12-13
---

# 前端产物体积预算、Web Vitals 门禁与零动态求值防线

随意引入整包工具库、未定宽高图片和点击回调同步大计算，会让单页工作台在弱网或低配笔记本上出现明显白屏、版面跳动与输入卡死。

## 核心规则
1. **产物体积预算与依赖卫生**：
   - 构建脚本开启 `metafile: true` 盘点实际进入产物的 `node_modules` 字节数，禁止整包导入重型库（`lodash`、`moment`）；能用原生 `Intl` / `URLSearchParams` 绝不引第三方包；
   - 非首屏重模块（大图表、富文本/代码编辑器）走路由或交互级动态 `import()`；核心首屏 JS 预算 `<= 150 KB gzip`（含必需画布引擎须设显式增量红线）。
2. **Core Web Vitals 三项底线**：
   - **LCP `<= 2.5s`**：关键内容直出，首屏主图加 `fetchpriority="high"`，非首屏图 `loading="lazy" decoding="async"`；
   - **CLS `<= 0.1`**：图片、画布与骨架屏一律声明显式 `width`/`height` 或 `aspect-ratio`，字体配 `font-display: swap`；
   - **INP `<= 200ms`**：重筛选/大 JSON 格式化避免同步阻塞主线程 `> 50ms`，必要时拆片或移交 Web Worker。
3. **CSP 零动态求值防线**：构建后扫描产物严禁出现 `eval(` 或 `Function(`（如 `frontend/build.mjs` 对 `lodash-es/_root.js` 的覆写校验），并自动生成 `vendor-licenses.txt`。

## 正反对照
```js
// BAD: 全量引入 + 未设尺寸引起 CLS + 隐蔽动态求值破坏 CSP
import _ from "lodash";
const img = `<img src="${url}">`; // 加载完成后把下方卡片顶跳

// GOOD: esbuild metafile 体积与 eval 硬门禁 + 固定尺寸防抖动 + 原生 API
const res = await build({ entryPoints: ["src/app.ts"], bundle: true, minify: true, metafile: true });
const out = await readFile("web/app.js", "utf8");
if (/\beval\s*\(|\bFunction\s*\(/.test(out)) throw new Error("Forbidden dynamic code eval");
const fmt = new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "medium" });
// <img src="..." width="640" height="360" loading="lazy" decoding="async" />
```

## 验收检查
- `npm run build` 输出 `metafile` 依赖清单与体积，产物扫描零 `eval(`/`Function(` 且 gzip 增量未破预算；Playwright 采集页面 `LCP <= 2500ms`、`CLS <= 0.1`、关键点击交互 `INP <= 200ms`。
