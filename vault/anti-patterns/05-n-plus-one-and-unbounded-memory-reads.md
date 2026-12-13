---
id: antipattern-05-n-plus-one-and-unbounded-memory-reads
title: 反模式 · N+1 循环查库与无界全量内存读取
asset_type: anti-pattern
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, sql, backend, performance]
when_not_to_use: 编译期或启动期已确认总行数恒小于 50 且体积小于 64KB 的静态配置表
tags: [anti-pattern, n-plus-one, oom, pagination, streaming, database, performance]
code_anchors: [internal/store/sqlite.go, internal/api/server.go]
last_verified_commit: 55eabf8
provenance: 后端查询性能排坑实录 + SQLite/HTTP 大文件流式治理规范
references: [https://use-the-index-luke.com/sql/partial-results/fetch-next-page, https://pkg.go.dev/bufio#Scanner, https://www.sqlite.org/queryplanner.html]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · N+1 循环查库与无界全量内存读取

## 典型失败模式（严禁出现）
1. **循环内逐条查库（N+1）**：先查出 N 条主记录，再在 `for` 循环里逐条查子表或逐个打开磁盘文件，列表扩到 1000 条立刻触发 1001 次往返 I/O，延迟雪崩。
2. **无 `LIMIT` 全表拖库与 `io.ReadAll` 整读大文件**：查询接口省略分页上限，或在读 HTTP Body / 百 MB JSONL 轨迹文件时一把 `os.ReadFile` / `io.ReadAll` 塞进内存，触发进程 OOM Kill。
3. **应用层拉全表再过滤排序**：把过滤、聚合和分页丢给应用内存循环，浪费磁盘扫描与 GC 压力。

## 正反对照
```go
// BAD: N+1 查库 + 无 LIMIT + 全量读大日志
runs, _ := db.Query("SELECT id FROM runs")
for _, r := range runs { _ = db.QueryRow("SELECT count(*) FROM events WHERE run_id=?", r.ID) }
raw, _ := os.ReadFile(traceJSONLPath) // 大轨迹文件直接 OOM

// GOOD: 单条聚合/批量查询 + 游标分页 + 流式逐行读取与硬顶
rows, _ := db.QueryContext(ctx, `
  SELECT r.id, COUNT(e.id) FROM runs r LEFT JOIN events e ON e.run_id=r.id
  WHERE r.id < ? GROUP BY r.id ORDER BY r.id DESC LIMIT ?`, cursor, min(limit, 100))
sc := bufio.NewScanner(io.LimitReader(f, maxReadBytes))
```

## 机械验证与拦截
- 集成测试挂载 SQL Query Counter：列表接口无论返回 10 条还是 100 条，SQL 执行次数必须恒为 `O(1)`（≤2 次）；大载荷读取测试校验超限提前截断且峰值内存有界。
