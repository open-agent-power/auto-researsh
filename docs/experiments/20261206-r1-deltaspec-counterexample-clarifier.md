# EXP-005：R1 边界反例提问 + 增量 `DeltaSpec` 接入与模糊需求盲审配对验证（2026-12-06）
- **模式**：日常快跑（Mode 1 · 模糊需求真题配对实跑 + 独立 `ar judge` 盲审；初步有效，小样本待扩量）
- **基线与对照**：`main` (`7819436`) + `gemini-3.5-flash-lite` (`--stream`)；基线 `R-SWE-02 v1.1` (`177173de`, `clarify=off`) vs 候选 `R-SWE-03-INTENT-DELTA-SPEC` (`e067e6d2`, `enforce` + `DomainPack` 反例澄清)
- **实测结果**：仓外独立盲审 **`0/1 (failed)` vs `1/1 (passed)`** | 公开回归 **`1/1 vs 1/1`** | `DeltaSpec v1 -> v2`（`clarification_rounds=1`, `rework_rounds=0`, `intent_hit_rate=1.0`）| 成本 `$0.00157 -> $0.00232`
- **真实使用感与 4 类归因**：无澄清基线虽过公开测试但猜错边界错误处理契约（典型 `intent_gap`）；候选经 1 轮 3 反例探针固化 `DeltaSpec v2` 并冻结入静态前缀后零返工一次过审，同时 `off/auto/enforce` 动态开关避免了清晰题目的 Crutch-to-Cage 拖累
- **结论与动作**：**保留** `DomainPack` 接口化接入、`fallback_triggered` 剥离标注、4 类失败归因与 `WorktreePool` 并发元数据锁；待 B 线隐藏需求模拟用户与 3 共享镜像合入后跑 15+ 题正式对照
