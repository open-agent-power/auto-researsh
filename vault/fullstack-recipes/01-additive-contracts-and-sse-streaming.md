---
id: fullstack-01-additive-contracts-and-sse-streaming
title: Additive-Only 跨语言契约演进与 SSE 实时事件流
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, typescript, python, http, sse, json-schema]
when_not_to_use: 纯进程内函数调用（无跨进程、跨语言或磁盘持久化边界）
tags: [contracts, schema, additive-only, sse, api, streaming]
code_anchors: [contracts/task-trial.schema.json, internal/api/server.go, frontend/src/r3-console.ts]
last_verified_commit: e332ce1
provenance: docs/core/principles.md v2.1 + internal/api SSE 实践
references: [https://html.spec.whatwg.org/multipage/server-sent-events.html, https://json-schema.org/understanding-json-schema/, https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events]
verified_runs: 1
updated: 2026-12-13
---

# Additive-Only 跨语言契约演进与 SSE 实时事件流

当 Go 后端、Python 演进脚本与 TypeScript 前端共用磁盘工件和 HTTP/SSE 接口时，随意改一个字段名就会瞬间炸掉另外两条线。

## 1. 跨语言契约 `Additive-Only` 演进铁律
- **小迭代只允许追加可选字段**（如增加 `fallback_triggered`、`failure_category`、`code_anchors`），Go 端使用 `omitempty`，Python/TS 消费端对缺失字段必须提供安全默认值；
- **禁止原地重命名、删字段或改变字段类型**（例如把 string 改成 object）；真需破坏性变更时，必须显式升级 `schema_version`（如 `v0.4 -> v0.5`）并保留旧版本读取兼容或提供迁移测试；
- 探索期高频变动参数统一放进预留扩展槽 `experimental_params: map[string]any`，免改冻结 Schema。

## 2. SSE 实时流工程规范（进度可视化基石）
- **服务端**：设置 `Content-Type: text/event-stream`、`Cache-Control: no-cache`、`Connection: keep-alive`，每次写入后立即 `Flush()`，并监听 `r.Context().Done()` 及时释放连接避免 Goroutine 泄漏；
- **事件结构统一带单调递增序号 `seq` + `event_type` + `timestamp` + `payload`**，支持先回放历史事件再无缝切入实时增量流；
- **前端**：切换选中任务或卸载组件时必须先调用 `activeEventSource.close()`，绝不留悬空连接；断连时清晰提示「实时流已断开 · 点击重连」，避免页面假装仍在运行。

## 验收检查
- 用旧版工件 JSON 喂给新版 Go/Python/TS 解析器零报错；切换 10 次 SSE 任务无泄漏连接。
