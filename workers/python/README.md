# Python Soft-Intelligence & Compute Workers

本目录承载无状态 Python 策略循环、外环进化与计算/训练 Worker（与历史 `src/autoresearch/` 物理隔离）。

## 目录分工（见 `docs/execution-guide-v1.md` §4）

- **主线 A（李昱鹏）**：
  - `agent_loop/`：内环 LLM 决策循环（Prefix-Cache 静态前缀结构 + S1 `Spec Compiler`），通过 Go `internal/aci` 网关执行工具与记账；
  - `reflect_gepa_sim.py`：外环 GEPA 反思诊断与 AWM / Google SIM 经验提炼；
  - `train_rft_lora.py`：Colab A100+ 离线 RFT LoRA / GRPO 训练脚本（增量 Checkpoint 落持久存储）。
- **主线 B（陈向东）**：
  - `eval_stats.py`：配对 McNemar 检验与 Bootstrap 95% CI 统计 Worker，供 Go `internal/gate` 调用。

> 当前目录为开工前骨架，具体脚本按 M1–M4 滚动里程碑逐步落入。
