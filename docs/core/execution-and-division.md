# Auto Research 任务主线、A/B 分工与工程指南（v1.4）

> **文档状态**：`Active Plan v1.4`（2026-12-06 对齐定版）。配合 [核心原则（v1.1）](principles.md)、[系统架构总览（v1.4）](architecture.md) 与 [开源复用与参考仓清单（v1.1）](reuse-catalog.md) 使用。
>
> **总主线一句话**：**现有 Go 通用底盘已经落地封板；从现在起不再堆底座工具，按“动态任务滚动队列（`R1 → R2 → R3 → R4 → R5`）”推进——做完一轮实证达标后自动解锁下一轮，把 SWE 闭环打穿并持续沉淀「配方（Recipe）+ OKS」核心资产。**
>
> **唯一主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：**`main`**

---

## 0. 已完成底座基线 vs 8 项纠偏铁律（防止重复劳动与跑偏）

1. **已交付底盘（`main` 已落地，正式封板）**：
   - 领域无关 **14 个 Go 核心包**（原有 `contracts / store / recipe / agentloop / aci / stopgates / scheduler / sandbox / proxy / judge / gate / oks / evalpack` + R1 新增 `domain`）+ `cmd/ar` / `cmd/ar-solve` / `cmd/ar-aci` + `workers/python/{eval_stats,reflect_gepa_sim}.py`；
   - **后续原则**：除非实战中真实撞到痛点并有轨迹证据，**不再新增底层基础包或重写内核**。
2. **此前 8 项底座纠偏（已消化固化，持续遵守）**：
   - 纯 Go 内环 `agentloop`（零高频 Go↔Python IPC）；Worktree 独立 `GOCACHE/TMPDIR` + `git clean -fdx`；Recipe `experimental_params: map[string]any` 扩展槽；`contracts.WorkspaceExecutor` 与 `domain.DomainPack` 解耦；无状态 CLI 诊断（常驻 LSP 入 R5）；标准强化 Docker（gVisor 入 R5）；R3/M4+ 再接轻前端与 `internal/api`；小样本先做非参数演化（RFT LoRA 攒够 100+ 盲审 `passed` 轨迹后入 R5）。

---

## 1. 动态滚动任务主线（事件驱动 `R1 → R2 → R3 → R4 → R5`）

> **滚动推进规则**：不画僵化甘特图；每轮聚焦明确最小门槛，上一轮真实闭环验收通过后立刻滚动推入下一轮。日常迭代 90% 跑 **Mode 1（1–3 题快跑看使用感）**；晋升主配方或收口门槛时启用 **Mode 2（独立盲审 + ≥15 题或诚实标小样本 + 剥离 `fallback_triggered` + 端到端算账）**。

| 轮次 | 本轮核心目标 | 关键交付与动作 | 解锁下一轮的真实门槛（Gate） |
| :--- | :--- | :--- | :--- |
| **R1（当前进行中）**<br>*插件解耦 + 意图闭环基建* | 把 SWE 抽成 1 号插件，打通“反例意图对齐 + 模拟用户 + 3 共享镜像”底座 | 1. **`internal/domain/`（骨架已落地）**：`DomainPack` + SWE 1 号插件 + `DeltaSpec` + `UserSimulator` 契约 + 4 类归因 + `FilterFormalTrials`<br>2. **Track A 接入**：SWE 反例澄清/增量活规格接入 `agentloop`（含 `ExperimentalParams` 控制松紧）<br>3. **Track B 考场升级**：隐藏需求 `User Simulator` + 真人抽样校准；构建 **Python / Go / Node+Playwright 3 个共享 Docker 镜像**；补全 `fallback_triggered` 与 4 类归因落盘 | 1–3 道含歧义真实 SWE 题跑通「反例提问 → 模拟器/真人回答 → 生成可用代码 → Docker 盲审 → 摩擦记录」全链路且 `fallback_triggered` 可剥离 |
| **R2**<br>*小样本配方进化* | 让 `Recipe` 从手写静态 JSON 进化为可自我迭代的核心资产 | 1. 开发 `workers/python/evolve_recipe.py`（整合 `reflect_gepa_sim.py`，实现**定向归因变异 + 新颖性去重 + 奥卡姆复杂度剪枝**）<br>2. 在**垂类 1（15+ 道 Python/Go 多文件与增量变更题）**跑 3–5 代内外部双循环 | 产生至少 1 版经 Mode 2 盲审与 McNemar 检验显著优于基线的实证配方（如 `R-SWE-v2`）并沉淀晋升 OKS 依据卡 |
| **R3**<br>*跨栈验证 + 可视化上车* | 验证方法论跨栈可迁移性，并上线轻量化人机决策台 | 1. **垂类 2（TS Web 微应用 + Playwright E2E + 人类手感摩擦评分）** 跑 `R-SWE-v2` 跨栈 A/B 验证<br>2. 挂接 Go `internal/api`（HTTP/SSE）与 TS `frontend/`（AntV X6）3 核心视图：**树搜索/事件流回放、四维帕累托看板、Mode B 审批** | SWE 配方在后端与前端双栈跑出正收益，且人类可通过前端回放事件流并做 Mode B 审批 |
| **R4**<br>*跨领域零改底盘扩充* | 证明 Go 底盘与配方进化器的领域无关复利价值 | 新增第 2 个领域插件 **`DomainPack #2`（材料 / 生物 / 科学计算）**（仅替换 `Clarifier` / `Toolkit` / `Evaluator`，Go 内核一行不改），产出非 SWE 配方 `R-SCI-01` | 新领域至少完成 1 轮受控闭环评测并沉淀领域配方与 OKS 卡片 |
| **R5（远期按门槛解锁）**<br>*权重进化与重型扩展* | 在轨迹与算力条件成熟后解锁重型能力，严禁提前过早优化 | 解锁 `workers/python/train_rft_lora.py`（RFT/GRPO）、AAW × 受控 Swarm 多角色协作、常驻 LSP、Rootless + `gVisor (runsc)` 与 `Dream-RSI` 睡眠巩固回放 | 必须先攒够 **≥100 条高净度盲审 `passed` 轨迹**、高配 GPU 就绪且确定不退化通用能力 |

---

## 2. A / B / 云端三线分工与文件所有权（零文件冲突）

> **一句话边界**：**A 线造选手与进化大脑（把软件做对、让配方变强）；B 线守考场与盲审真值（定插件契约、跑 User Simulator、客观出分并管好资产晋升）；云端定时任务持续输入前沿依据防止闭门造车。**

| 职责线 | 核心定位 | 负责目录与关键产出 |
| :--- | :--- | :--- |
| **主线 A（李昱鹏）**<br>*造工具/选手 + 配方进化* | 让 Agent 接得住模糊意图、手感极顺，并靠小样本演化把配方越改越强 | - **R1 接入**：实现 `domain.IntentClarifier` 的真实 SWE 反例澄清与增量活规格（接入 `internal/agentloop/`）<br>- **R2 主力**：小样本配方进化器 `workers/python/evolve_recipe.py`（定向变异 + 去重 + 奥卡姆剪枝）<br>- 持续打磨 `agentloop` / `aci` / `stopgates` / `scheduler` 与使用/演进 `store` / `recipe`<br>- **本地仓外拉取 A 线参考仓**（`OpenHands` / `eino` / `spec-kit` / `OpenSpec` / `openevolve` / `ShinkaEvolve` / `dspy` / `AWM` / `ExpeL`），每次改进沉淀 `OKS` 草稿卡 |
| **主线 B（陈向东）**<br>*插件契约 + 考场评测 + 资产治理* | 钉死可插拔契约，构建带模拟用户的真实 SWE 盲审考场，保证成绩绝对客观、配方资产真实可复利 | - **R1 基建（契约已落地）**：`internal/domain/` 极薄 `DomainPack` 接口与 SWE 1 号插件骨架<br>- **R1–R3 考场升级**：从单函数烟测升级至**多文件真实 SWE + `User Simulator`（持隐藏需求）+ 真人抽样校准**（`eval_packs/` & `$AR_EVAL_SECRETS_DIR`）<br>- **防污染与护栏**：`judge` / `gate` / `eval_stats.py` 强制剥离 `fallback_triggered` 与 `infra_noise` 试次、统计 4 类失败归因标签、构建维护 **3 个共享 Docker 底座镜像**（`sandbox` / `proxy`）<br>- **资产把关**：负责 `recipes/` 与 `kb/oks/wiki/`（含 `model_tier` / `deprecated` 减法清理）的 Mode-2 晋升，并主导 R3 轻前端挂接与 R4 `DomainPack #2` |
| **云端定时任务（Gemini）**<br>*人机共学领航 + 防跑偏* | 每周 2 次精读前沿范式与踩坑反例，防闭门造车与颅内高潮 | - 产出一份给人类 3 分钟读懂的洞察 & 红队反问 + 给 Agent 吃的 `oks-candidate/v0.4` 草稿卡<br>- 归档至 Google Drive `AutoResearch-OKS/04-References-and-Muse/`，团队审核后拉回 `kb/oks/drafts/` |

---

## 3. 质量与防跑偏检查清单（每周退出或合入前必查）

- [ ] **还在无止境叠底座工具吗？** 新增代码是否严格落在 3 个增量新模块及当前真实痛点上，未在无轨迹证据下加厚内核？
- [ ] **是“拐杖”还是“牢笼”？** 新增流程控制是否允许通过 `Recipe` 动态调节或取消，而非写死在 Go 内核？
- [ ] **模拟用户与兜底隔离守住了吗？** 进化期是否用隐藏需求 `User Simulator` + 真人抽样校准？`fallback_triggered: true` 样本是否已剔除出正式对照统计？
- [ ] **行动有依据、失败有归因、OKS 有减法吗？** 新设计与配方调整是否引用了 `OKS-xxx` 依据卡？失败是否打了 4 类标签？过期/冲突 OKS 卡是否及时标 `deprecated`？
- [ ] **基础物理底线守住了吗？** `go test -count=1 -race ./...` 全绿、`ar check-boundaries` 零违规、3 个共享 Docker 底座可复用、仓外 `$AR_EVAL_SECRETS_DIR` 与密钥绝不入 Git。
