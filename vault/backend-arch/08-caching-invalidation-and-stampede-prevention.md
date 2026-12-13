---
id: backend-08-caching-invalidation-and-stampede-prevention
title: 缓存边界、单飞防击穿（Stampede）与确定性失效
asset_type: backend-arch
vertical: swe-backend
status: verified
applies_to: [go, python, typescript, backend, performance]
when_not_to_use: 毫秒级强一致余额扣减、分布式锁状态或单次离线批处理任务
tags: [cache, singleflight, stampede, ttl, invalidation, memory-bound]
code_anchors: [internal/agentloop/prefix_cache.go, internal/store/store.go]
last_verified_commit: 55eabf8
provenance: Go singleflight 范式 + Meta Memcache 工程要点 + internal/agentloop 前缀缓存实践
references: [https://pkg.go.dev/golang.org/x/sync/singleflight, https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/nishtala, https://developer.mozilla.org/en-US/docs/Web/HTTP/Caching]
verified_runs: 1
updated: 2026-12-13
---

# 缓存边界、单飞防击穿（Stampede）与确定性失效

## 1. 缓存安全与一致性铁律
1. **严禁无界缓存与同步过期雪崩**：所有进程内缓存必须绑定**最大条目/字节数淘汰（LRU/LFU）+ TTL + ±10% 随机抖动（Jitter）**，禁止裸 `map[string]any` 无限增长或整点齐刷刷过期压垮数据库。
2. **单飞合并防击穿（Stampede）与短负缓存防穿透**：冷 Key 或过期热点 Key 回源必须经 `singleflight.Group` 合并并发请求（同一时刻仅放行 1 个回源）；高频查无结果的 Key 写入短 TTL 负缓存（15–60s）防止恶意穿透。
3. **确定性失效优于双写猜一致**：可变实体写库成功后执行 **Cache-Aside 删除旧键**（非先改缓存后写库）；不可变编译/摘要产物直接将内容 SHA-256 编入 Key（Immutable Key），彻底消灭失效竞态。

## 正反对照
```go
// BAD: 裸全局 map 无容量上限、无锁竞态，且高并发冷 Key 瞬间打爆数据库
var cache = map[string]Summary{}
if v, ok := cache[id]; ok { return v, nil }
v, err := db.LoadSummary(ctx, id) // 100 并发全部回源（Stampede）

// GOOD: 有界 LRU + TTL Jitter + singleflight 合并并发回源
if v, ok := c.lru.Get(key); ok { return v, nil }
res, err, _ := c.sf.Do(key, func() (any, error) {
    v, err := c.loader(ctx, key)
    if err == nil { c.lru.Set(key, v, withJitter(5*time.Minute, 0.1)) }
    return v, err
})
```

## 验收检查
- 并发 50 goroutine 同时读取同一冷 Key 的 `-race` 单测中，底层 `loader` 调用次数严格等于 `1`；写入超容量条目后内存占用不越界。
