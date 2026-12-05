# Python Heavy-Brain & Compute Workers

本目录仅承载低频批处理重脑与科学/统计 Worker（与历史 `src/autoresearch/` 物理隔离）。
高频内环 LLM 决策循环已收归 Go `internal/agentloop/`，以消除 Go ↔ Python 跨进程胶水协议。

## 目录分工（见 `docs/execution-guide-v1.md` §4）

- **主线 A（李昱鹏）**：
  - `reflect_gepa_sim.py`：外环 GEPA 反思诊断、AWM / Google SIM 经验提炼与 Recipe 变异（M4 主力非参数进化）；
  - `eval_stats.py`：配对 McNemar 检验与 Bootstrap 95% CI 统计 Worker，供 `internal/gate` 与批次评测调用；
  - 公开题库采集与基线脚本（写入 `eval_packs/catalog.yaml`，严禁触碰仓外 `$AR_EVAL_SECRETS_DIR`）；
  - `train_rft_lora.py`（**P2**）：攒够 100+ 物理隔离盲审 `passed` 轨迹后启动 RFT LoRA / GRPO 训练。
- **主线 B（陈向东）**：
  - 消费上述统计接口，并将 `internal/api` + 前端对接从前 3 周关键路径移至 M4+。

> 当前目录为开工前骨架，按 M3–M4 / P2 滚动里程碑逐步落入。
