---
id: fullstack-09-realtime-web-cockpit-control-plane
title: 实时 Web 控制面驾驶舱：SSE 增量流、审批闭环与视图解耦
asset_type: fullstack-recipe
vertical: swe-core
status: verified
applies_to: [go, typescript, web, sse, api]
when_not_to_use: 无人工观测或审批交互的纯后台批处理 CLI 工具
tags: [cockpit, control-plane, sse, replay, approval, frontend, backend]
code_anchors: [internal/api/server.go, frontend/src/r3-console.ts, internal/sweflow/engine.go]
last_verified_commit: 55eabf8
provenance: R3 驾驶舱（r3-console.ts）与 Go API 控制面联动实践 + WHATWG SSE 规范
references: [https://html.spec.whatwg.org/multipage/server-sent-events.html, https://developer.mozilla.org/en-US/docs/Web/API/EventSource, https://pkg.go.dev/net/http#Flusher]
verified_runs: 1
updated: 2026-12-13
---

# 实时 Web 控制面驾驶舱：SSE 增量流、审批闭环与视图解耦

## 1. 前后端控制面协同铁律
1. **视图与研究真值严格解耦**：驾驶舱只消费后端只读投影（`/api/runs`、`/api/verdicts`、`/api/evolution`）与受控审批接口（`promote`/`deprecate`/`dispatch`）；前端画布坐标或筛选状态绝不覆写后端实验结论、评测协议与状态机。
2. **SSE 断点续传、心跳保活与取消清理**：服务端每条 SSE 事件带单调递增 `id:` 与 `event:`，定期发 `: ping\n\n` 心跳并在每次推送前监听 `r.Context().Done()` 立刻退出；前端切页必调 `cleanupInteractive()` 主动 `close()` 连接与 `AbortController.abort()`，杜绝后台空跑。
3. **审批闭环拒绝乐观假成功**：点击晋升/驳回/派发立刻禁用按钮防双击重放，提交 `reviewer` 与原因并等待后端落盘 `200/201` 确认后再拉取最新快照重绘。

## 正反对照
```ts
// BAD: 切页不清理定时/流连接，且未等服务端确认就直接把状态标成“已晋升”
setInterval(() => fetch('/api/runs'), 1000);
card.status = 'promoted'; // 服务端若 409 冲突，界面仍显示假成功
fetch('/api/oks/promote', { method: 'POST', body });

// GOOD: 受控生命周期清理 + 禁用防重放 + 服务端落盘确认后再刷新
const ac = new AbortController();
registerCleanup(() => { es.close(); ac.abort(); });
btn.disabled = true;
const res = await fetchJSON('/api/oks/promote', { method: 'POST', signal: ac.signal, body });
if (res.ok) await reloadAll();
```

## 验收检查
```bash
go test -count=1 -race ./internal/api/...
```
- 验证客户端中途断开 SSE 零 goroutine 泄漏；前端路由反复切换零残留定时器或重复请求。
