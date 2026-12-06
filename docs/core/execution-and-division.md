# Auto Research 任务主线、A/B 分工与工程指南（v1.3）

> **文档状态**：`Active Plan v1.3`（2026-12-06 定版）。配合 [核心原则（v1.1）](principles.md)、[系统架构总览（v1.3）](architecture.md) 与 [开源复用与参考仓清单（v1.1）](reuse-catalog.md) 使用。
>
> **总主线一句话**：**现有 Go 通用底盘已经落地封板；从现在起不再堆底座工具，集中火力只做 3 个增量可插拔新模块，把“SWE 意图对齐到可用软件”闭环打穿，持续产出带正反实证的「配方（Recipe）」核心资产。**
>
> **唯一主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：**`main`**

---

## 0. 已完成底座基线 vs 当前新主线（防止重复劳动与跑偏）

1. **已交付底盘（`main @ 571fff8` 及本轮积木，正式封板）**：
   - 领域无关 13 个 Go 核心包（`contracts / store / recipe / agentloop / aci / stopgates / scheduler / sandbox / proxy / judge / gate / oks / evalpack`）+ `cmd/ar` / `cmd/ar-solve` / `cmd/ar-aci` + `workers/python/{eval_stats,reflect_gepa_sim}.py`；
   - **后续原则**：除非实战中真实撞到痛点并有轨迹证据，**不再新增底层基础包或重写内核**。
2. **此前 8 项底座纠偏（已消化固化，持续遵守）**：
   - 纯 Go 内环 `agentloop`；Worktree 独立 `GOCACHE/TMPDIR` + `git clean -fdx`；Recipe `experimental_params: map[string]any` 扩展槽；`contracts.WorkspaceExecutor` 解耦；无状态 CLI 诊断（常驻 LSP 入 P2）；标准强化 Docker（gVisor 入 P2）；前 3 周零前端/零 API（M4+ 套壳）；小样本先做非参数演化（RFT LoRA 攒够 100+ 盲审 `passed` 轨迹后入 P2）。

---

## 1. 下一阶段主线任务：只增量构建 3 个新模块，打穿 SWE 与配方资产闭环

> **推进节奏（双轨松紧）**：日常迭代 90% 时间跑 **Mode 1（1–3 题看使用感与意图命中，绝不卡死）**；只有在固化默认主配方、或周会正式下结论时启用 **Mode 2（独立盲审 + ≥15 题或诚实标小样本 + 剥离 `fallback_triggered` + 端到端算账）**。

### Phase N1 · `DomainPack` 插件解耦 + 意图对齐 + 3 共享考场镜像
- **目标**：把 SWE 从硬编码假设里抽成 1 号标准插件，上线“反例澄清 + 增量活规格”与考场侧 `User Simulator`。
- **关键交付**：
  1. **新模块 1（`internal/domain/`）**：定义极薄 `DomainPack` 接口（`Clarifier` / `Toolkit` / `Evaluator`），支持 Recipe 控制约束松紧，防“拐杖变牢笼”；
  2. **新模块 2（SWE 意图反例对齐 & 增量活规格）**：借鉴 `OpenSpec` + `Spec Kit`，执行前输出最小契约 + 2–3 个最易偏边界反例；执行后结构化记录 `Intent Gap / Friction` 与 4 类失败归因标签；
  3. **考场侧 `User Simulator` + 真人抽样校准**：B 线考场持隐藏完整需求运行模拟器回答 A 线澄清提问，每次抽样 2–3 题交由真人上手打分校准；
  4. **基建对齐**：固化 **Python / Go / Node+Playwright 3 个共享 Docker 底座镜像** 并明确 Docker 运行宿主机归属；`task_trial.json` / `lineage_receipt.json` 增加 `fallback_triggered` 标记。

### Phase N2 · 小样本配方进化器 + 真实 SWE 闭环对照首跑
- **目标**：让“配方（Recipe）”从手写静态 JSON 进化为可自我迭代的核心资产。
- **关键交付**：
  1. **新模块 3（`workers/python/evolve_recipe.py`）**：整合 `reflect_gepa_sim.py`，吸收 `OpenEvolve` + `ShinkaEvolve` 的定向归因变异、新颖性拒绝去重与**奥卡姆复杂度剪枝**；
  2. **真实 SWE 闭环评测**：超越 `more_itertools` 单函数修 Bug 烟测，在多文件功能构建与增量需求变更任务上，跑通「意图澄清 → 构建 → 盲审 + E2E + 摩擦评分 → 配方进化 → 复验」完整对照，沉淀首批带正反实证的 `recipes/` 与 `kb/oks/` 依据卡；
  3. **M4+ 轻前端套壳**（可选，待 CLI 闭环跑顺后）：再接 `internal/api` 与 TS 决策台。

### Phase P2 · 跨领域插拔扩展与重型能力升级（不卡当前 SWE 主线）
- **跨领域直接复用**：新增 **材料 / 生物 DomainPack 插件**（更换领域问题编译、领域计算/仿真工具、领域裁判），底层 Go 底盘与配方进化引擎直接复用；
- **重型能力按需解锁**：常驻 LSP（`gopls` 等）、Rootless + `gVisor (runsc)`、攒够 **100+ 盲审 `passed` 轨迹** 后的 `train_rft_lora.py`（H100 / 高配 Colab GPU RFT/GRPO）。

---

## 2. A / B / 云端三线分工与文件所有权（零文件冲突）

> **一句话边界**：**A 线造选手与进化大脑（把软件做对、让配方变强）；B 线守考场与盲审真值（定插件契约、跑 User Simulator、客观出分并管好资产晋升）；云端定时任务持续输入前沿依据防止闭门造车。**

| 职责线 | 核心定位 | 负责目录与关键产出 |
| :--- | :--- | :--- |
| **主线 A（李昱鹏）**<br>*造工具/选手 + 配方进化* | 让 Agent 接得住模糊意图、手感极顺，并靠小样本演化把配方越改越强 | - **新模块 2**：SWE 意图反例澄清与增量活规格（接入 `internal/agentloop/`）<br>- **新模块 3**：小样本配方进化器 `workers/python/evolve_recipe.py`（定向变异 + 去重 + 奥卡姆剪枝）<br>- 持续打磨 `agentloop` / `aci` / `stopgates` / `scheduler` 与使用/演进 `store` / `recipe`<br>- **本地仓外拉取 A 线参考仓**（`OpenHands` / `eino` / `spec-kit` / `OpenSpec` / `openevolve` / `ShinkaEvolve` / `dspy` / `AWM` / `ExpeL`），每次改进沉淀 `OKS` 草稿卡 |
| **主线 B（陈向东）**<br>*插件契约 + 考场评测 + 资产治理* | 钉死可插拔契约，构建带模拟用户的真实 SWE 盲审考场，保证成绩绝对客观、配方资产真实可复利 | - **新模块 1**：`internal/domain/` 极薄 `DomainPack` 插件接口<br>- **考场升级**：从单函数烟测升级至**多文件真实 SWE + `User Simulator`（持隐藏需求）+ 真人抽样校准**（`eval_packs/` & `$AR_EVAL_SECRETS_DIR`）<br>- **防污染与护栏**：`judge` / `gate` / `eval_stats.py` 强制剥离 `fallback_triggered` 试次、统计 4 类失败归因标签、维护 **3 个共享 Docker 底座镜像**（`sandbox` / `proxy`）<br>- **资产把关**：负责 `recipes/` 与 `kb/oks/wiki/`（含 `model_tier` / `deprecated` 减法清理）的 Mode-B 晋升 |
| **云端定时任务（Gemini）**<br>*人机共学领航 + 防跑偏* | 每周 2 次精读前沿范式与踩坑反例，防闭门造车与颅内高潮 | - 产出一份给人类 3 分钟读懂的洞察 & 红队反问 + 给 Agent 吃的 `oks-candidate/v0.4` 草稿卡<br>- 归档至 Google Drive `AutoResearch-OKS/04-References-and-Muse/`，团队审核后拉回 `kb/oks/drafts/` |

---

## 3. 质量与防跑偏检查清单（每周退出或合入前必查）

- [ ] **还在无止境叠底座工具吗？** 新增代码是否严格落在 3 个增量新模块及当前真实痛点上，未在无轨迹证据下加厚内核？
- [ ] **是“拐杖”还是“牢笼”？** 新增流程控制是否允许通过 `Recipe` 动态调节或取消，而非写死在 Go 内核？
- [ ] **模拟用户与兜底隔离守住了吗？** 进化期是否用隐藏需求 `User Simulator` + 真人抽样校准？`fallback_triggered: true` 样本是否已剔除出正式对照统计？
- [ ] **行动有依据、失败有归因、OKS 有减法吗？** 新设计与配方调整是否引用了 `OKS-xxx` 依据卡？失败是否打了 4 类标签？过期/冲突 OKS 卡是否及时标 `deprecated`？
- [ ] **基础物理底线守住了吗？** `go test -count=1 -race ./...` 全绿、`ar check-boundaries` 零违规、3 个共享 Docker 底座可复用、仓外 `$AR_EVAL_SECRETS_DIR` 与密钥绝不入 Git。
