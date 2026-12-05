# EXP-001：A+B 全链路确定性闭环联调（`SQLiteStore` + `agentloop` + `judge`，非真实 LLM 推理）（2026-12-05）

- **模式**：日常快跑（Mode 1 集成检验，使用确定性 OpenAI HTTP 替身，非真实 GPU/API 推理能力结论）
- **基线与对照**：主线 `main` · `recipes/swe/R-SWE-02-DEFECT-REPAIR.json`（`40a5f8d0`）+ `kb/oks` 快照 + `SQLiteStore` WAL
- **实测结果**：`TestFullABPipelineWithSQLiteWALOKSAndBlindJudge` 通过 — 5 条 SHA-256 全过、盲审 `status=passed`、账本精确结算无残留预留、记录全量不可变事件
- **真实使用感与卡点**：确定性 `agentloop → contracts → judge → SQLiteStore` 零胶水无缝打通；真模推理与工具纠错体感待 GPU 端点接通后在 EXP-002 补测
- **结论与动作**：保留链路测试入 CI；下一步等新显卡网关/OAuth Token 端点就绪后直接切真实 `Qwen/Qwen2.5-Coder-32B-Instruct-AWQ` 跑 3 道黄金烟测
