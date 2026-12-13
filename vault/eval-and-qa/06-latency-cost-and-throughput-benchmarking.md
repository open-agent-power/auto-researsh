---
id: eval-06-latency-cost-and-throughput-benchmarking
title: 尾延迟分位数、Token/费用单账与可复现吞吐压测规范
asset_type: eval-and-qa
vertical: swe-core
status: verified
applies_to: [go, python, benchmark, performance, llm, eval]
when_not_to_use: 纯文档排版或无延迟 SLA 与计费敏感度的一次性离线小脚本
tags: [benchmark, latency, p95, p99, cost, throughput, regression]
code_anchors: [workers/python/eval_stats.py, contracts/task-trial.schema.json, internal/gate/gate.go]
last_verified_commit: 55eabf8
provenance: Go testing.B / benchstat 统计规范 + contracts/task-trial.schema.json 成本耗时契约 + workers/python/eval_stats.py
references: [https://pkg.go.dev/testing#hdr-Benchmarks, https://pkg.go.dev/golang.org/x/perf/cmd/benchstat, https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents]
verified_runs: 1
updated: 2026-12-13
---

# 尾延迟分位数、Token/费用单账与可复现吞吐压测规范

只汇报“平均耗时快了 15%”或“单次调用只要 0.01 美元”是工程与 Agent 评测最隐蔽的谎言——均值会掩盖 P99 尖峰毛刺，单次价格会隐藏多轮重试与失败返工的真实总账。

## 核心规则
1. **分位数 + 预热 + 同环境配对（拒绝均值幻觉）**：
   - 所有服务/算法基准必须先经过预热（Warmup，排除冷启动编译/建连噪声），采样输出 **`p50` / `p95` / `p99`、`max`、吞吐（ops/s）与错误率**；
   - Go 核心热路径采用 `go test -bench=. -benchmem -count=10` 并将基线/候选交由 `benchstat` 做统计显著性比对，禁止单次跑分下结论。
2. **AI/Agent 必须核算端到端成功单价（Cost-Per-Success）**：
   - 每次 `task-trial` 落盘 `tokens.prompt`、`tokens.completion`、`cost_usd`、`wall_clock_s` 与 `repair_rounds`；
   - 汇总成本时必须计入**所有失败试次与修复轮次**，核心经济指标统一报 **每次成功交付总成本（`total_cost_usd / passed_tasks`）** 与配对 Bootstrap 95% CI（`workers/python/eval_stats.py`）。
3. **明确退化预算门禁**：固定数据集切片、并发数与随机种子；核心路径 `p95`、`allocs/op` 或 `cost_per_success` 恶化超预设阈值（如 `> +15%`）触发阻断，必须附带质量收益权衡说明。

## 正反对照
```bash
# BAD: 单次计时取均值，不含内存分配与失败重试开销
go test -bench=BenchmarkRecall -count=1

# GOOD: 10 轮采样 + 内存分配统计 + benchstat 显著性对比
go test -bench=BenchmarkRecall -benchmem -count=10 ./internal/... > new.bench
benchstat old.bench new.bench
```
```python
# GOOD: Agent 经济总账计入全部失败与返工轮次，绝不只算成功样本单价
cost_per_success = sum(t["cost_usd"] for t in formal_trials) / max(1, sum(t["status"] == "passed" for t in formal_trials))
p95_s = sorted(t["wall_clock_s"] for t in formal_trials)[int(0.95 * (len(formal_trials) - 1))]
```

## 验收检查
- 基准报告同时列明样本数 `N`、预热轮次、`p50/p95/p99`、`allocs/op`、错误率及全口径 `cost_per_success`；同环境配对对比无未授权的 `> 15%` 尾延迟或成本退化。
