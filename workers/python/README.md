# Python Heavy-Brain & Evaluation Workers

本目录仅承载低频批处理重脑与统计学/评测 Worker（与历史 `src/autoresearch/` 物理隔离）。
高频内环 LLM 决策循环已收归 Go `internal/agentloop/`，以消除 Go ↔ Python 跨进程胶水协议。

## 目录分工（一刀切：A 造工具/选手，B 做考场/评测，见 `docs/core/execution-and-division.md` §4）

- **主线 A（李昱鹏 · 造工具 / 选手）**：
  - `reflect_gepa_sim.py`：外环 GEPA 反思诊断、AWM / Google SIM 经验提炼与 Recipe 变异（M4 主力非参数进化）；
  - `train_rft_lora.py`（**P2**）：攒够 100+ 物理隔离盲审 `passed` 轨迹后启动 RFT LoRA / GRPO 训练。
- **主线 B（陈向东 · 做考场 / 评测）**：
  - `eval_stats.py`：配对 McNemar 检验与 Bootstrap 95% CI 统计 Worker，配合 Go `internal/gate` 输出客观 `batch_verdict.json`；前 3 周不接 `internal/api` 与前端。

> 当前目录为开工前骨架，按 M3–M4 / P2 滚动里程碑逐步落入。
