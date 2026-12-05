# EXP-002：真实 LLM 三语言黄金烟测端到端实跑与工具手感纠偏（`ar-solve` + `SQLiteStore` + 隔离 `judge`）（2026-12-05）

- **模式**：日常快跑（Mode 1 · 3 道 `smoke` 黄金烟测：Python `more_itertools` / Go `bounded_queue` `-race` / JS `semver`；小样本探索，非 15+ 题正式统计结论）
- **基线与对照**：`main` (`de8eac4`) + `gemini-3.5-flash-lite`（OpenAI HTTP）+ `recipes/swe/R-SWE-02-DEFECT-REPAIR.json` (`40a5f8d0`) + `SQLiteStore` WAL
- **实测结果**：盲审通过 **`3/3`**（`status=passed`）| 既有回归 **`3/3`** | 5 条 SHA-256 **`3/3`** 全绿 | 步数 `20 / 10 / 8` 步 | 3 题累计总成本 **`$0.013551`**（`frozen_unknown_usd=0`）
- **真实使用感与卡点**：首轮撞题抓到 3 处高频痛点——① 16 条历史滑窗致第 9 轮起遗忘前文陷入重读死循环；② 静态上下文缺 `public_test_cmd` 致白费 5 轮盲猜 `pytest`；③ 工具调用模型缺少显式 `finish_task` 动作及 429 `retryDelay` 退避。修复后 Go/JS 分别 10 步/8 步一次成稿过审
- **结论与动作**：**保留** `cmd/ar-solve` 与 `agentloop` 三项手感修复合入 `main`；下一步接 32B 本地显卡端点对比步数，并在垂类 1（15+ 题）扩量验证
