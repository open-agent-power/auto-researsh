# EXP-006：Gate R1 全链路收口（UserSimulator + Rootless Docker 盲审）与 R2 `evolve_recipe.py` 首轮闭环（2026-12-06）
- **模式**：日常快跑 + Gate R1 收口（Mode 1 · 2 道 Python/Node22 多文件模糊需求真题 + 强化 Docker 盲审；`n=2<15` 按规标 `inconclusive`）
- **基线与对照**：`main` (`e070cba`) + `gemini-3.5-flash-lite` (`--stream`)；基线 `R-SWE-02 v1.1` (`177173de`, `off`) vs `R-SWE-03` (`e067e6d2`, `enforce`) vs R2 演化冠军 `R-SWE-02-DEFECT-REPAIR-g1c1` (`c319b15f`, `auto`)
- **实测结果**：Docker 盲审（`ar-base-python:3.12-slim` + `ar-base-node-playwright:22-bookworm`）**`0/2` → `2/2` → `2/2 passed`** | 回归 `2/2` | `UserSimulator` 人工校准一致率 `1.0 (2/2)` | `fallback_triggered` 自动剥离 `1` 条 | 均费 `$0.00118 / $0.00167 / $0.00203`
- **真实使用感与 R2 进化**：基线全败于边界契约缺失（`intent_gap=2`）；`evolve_recipe.py`（中位数+MAD sigmoid $\times \frac{1}{1+\text{children}}$ + 指纹去重 + 奥卡姆反膨胀 Bandit，依据 `OKS-RADAR-20261206-02`）从基线自主演化出轻量化 `auto` 澄清配方（胜过同预算宽随机采样 `+0.017`），回灌 Docker 盲审零返工 `2/2 passed`
- **结论与动作**：**Gate R1 正式达标收口**；保留 `evolve_recipe.py` 与 3 套共享镜像，推进 **R2 垂类 1（15+ 题）3–5 代正式演化与 McNemar 盲审**
