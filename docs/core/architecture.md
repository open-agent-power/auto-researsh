# Auto Research 核心架构收敛书（v1.3 · 底盘封板与可插拔配方闭环）

> **文档状态**：`Active Architecture v1.3`（2026-12-06 收口定版）。明确区分 **已落地封板的 Go 底盘** 与 **接下来增量构建的 3 个新模块（`Proposed`）**，不再继续叠厚底层工具。
>
> **唯一代码主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：`main`  
> **核心原则**：[核心原则与双轨松紧机制（v1.1）](principles.md)  
> **配套分工与任务主线**：[分工、主线任务与纠偏（v1.3）](execution-and-division.md)  
> **参考仓与依据清单**：[开源复用、本地参考仓与论文清单（v1.1）](reuse-catalog.md)

---

## 1. 产品定位与第一性原理

### 1.1 一句话定位
- **长期内核（North Star）**：**领域无关的可插拔 Go 底盘（Chassis）+ 经过实证进化沉淀的配方资产库（Recipes + OKS）**。模型每半年换代、工具壳容易被抄，真正能产生复利的护城河是**带正反实证履历的可执行配方**。
- **一号旗舰实战主线（先打穿，再扩领域）**：攻克**软件工程（SWE）真实闭环科研**——解决「**人类一开始说不清自己到底要什么 → 反例意图对齐与活规格 → 最小可用构建 → 人类体验挑刺（摩擦信号） → 小样本配方自我进化**」。后续扩展至**材料、生物**等科研领域时，**零改底盘，只换领域插件**。

### 1.2 核心第一性原理（对照业界成熟实践校准）
1. **底盘可插拔，防止“拐杖变牢笼（Crutch-to-Cage）”**：对标 `DeepSeek Harness (dsh)` 与 `OpenHands SDK`，弱模型需要强护栏（拐杖），但把流程和工具写死在内核会成为强模型与跨学科任务的牢笼。约束松紧与阶段流转必须由 **Recipe（配方）** 动态驱动，而不是硬编码进 Go 内核。
2. **用少量原子工具做减法，靠事件流解决长程失忆**：砍掉臃肿工具集只留极简 ACI 原语 + 无状态 CLI 检查；用不可变事件流（Event Log）+ 严格静态前缀（Prefix Cache）保持长程状态与成本可控。
3. **活规格对齐人类意图，双层反馈替代纯粹真人消耗**：对标 `OpenSpec`（增量 Delta Spec）+ `GitHub Spec Kit`（`/clarify` 显式门禁），在编码前先用极简反例把模糊需求钉准；批量进化期由考场侧 **`User Simulator`（持隐藏完整需求）** 自动应答并量化意图命中与返工轮次，每轮仅抽样交由真人体验校准手感。
4. **物理隔离盲审防 Goodhart 作弊，奥卡姆剪枝防配方膨胀**：对标 *AlphaEvolve* / *ShinkaEvolve* / *Darwin Gödel Machine* 的核心教训——严防刷单测作弊、严防兜底切模型污染对照账、严防演化过程代码与配方越改越臃肿（复杂度剪枝 + 四维帕累托）。

---

## 2. 仓库实现现状 vs 下一阶段增量边界

### 2.1 已落地封板的领域无关底盘（`Implemented on main`）
当前 `internal/` 已有 **13 个 Go 核心包**、3 个 CLI 入口（`cmd/ar`、`cmd/ar-solve`、`cmd/ar-aci`）以及 Python 外环脚本（`eval_stats.py`、`reflect_gepa_sim.py`、`train_rft_lora.py`），**工程底座已足够扎实，不再盲目加厚**：

| 层级 | 已落地模块 | 核心能力 |
| :--- | :--- | :--- |
| **契约与工件** | `contracts/`、`internal/contracts` | 8 份 v0.4 Schema（含 `experimental_params` 扩展槽）、`WorkspaceExecutor` 统一执行接口、5 条跨文件 SHA-256 核验 |
| **持久化与配方** | `internal/store`、`internal/recipe` | `FileStore` / 事件溯源原子账本（`RESERVED` → `UNKNOWN_PENDING` 冻结 + 全局熔断）、配方冻结与 6 原语映射 |
| **纯 Go 执行内环** | `internal/agentloop`、`internal/aci`、`internal/stopgates`、`internal/scheduler` | 直连 vLLM / Gemini OpenAI HTTP（含 SSE/重试/工具调用容错）、Prefix-Cache 拼接、3 道硬门禁与 `git clean -fdx`、多 Worktree + 独立 `GOCACHE/TMPDIR` + `SWE-Search` |
| **考场、盲审与统计** | `internal/sandbox`、`internal/proxy`、`internal/judge`、`internal/gate`、`internal/evalpack`、`workers/python/eval_stats.py` | 标准强化 Docker（`--network=none --read-only --user`）、外置 Egress 代理、Python/Go/Node 多语言隔离盲审、Group Split 防泄漏、四维帕累托 + McNemar/Bootstrap 裁决 |
| **本地记忆与外环** | `internal/oks`、`kb/oks/`、`workers/python/reflect_gepa_sim.py` | 冷热三层 OKS 资料库（`drafts/→wiki/` + `dir_sha256` 快照）、DSPy GEPA / AWM / ExpeL 反思雏形 |

### 2.2 接下来只增量构建的 3 个新模块（`Proposed Next Modules`）
直接挂在现有封板底盘之上，打通“SWE 真实闭环 → 持续产出更强 Recipe 资产”：

```mermaid
flowchart TB
    HUMAN["人类模糊需求 / 真人抽样校准"] -->|"反例澄清 & 摩擦反馈"| CLARIFY["新模块 2 · 意图对齐 & 活规格 + 摩擦记录<br/>(对标 OpenSpec + Spec Kit)"]
    SIM["考场 User Simulator (持隐藏完整需求)<br/>批量自动化提问-构建评测"] <-->|"批量模拟对话 & Intent Gap"| CLARIFY

    CLARIFY -->|"结构化活规格 Delta Spec"| DOMAIN["新模块 1 · 极薄领域插件口 internal/domain<br/>(DomainPack: Clarifier / Tools / Evaluator)"]

    subgraph CHASSIS["已封板 · 领域无关 Go 通用底盘 (不再加厚)"]
        direction TB
        REC["recipe (含 experimental_params + 约束松紧)"] --> LOOP["scheduler -> agentloop -> stopgates -> aci -> store"]
        LOOP -->|"runs/run_id/ (含 fallback_triggered & 4类归因)"| JUDGE["sandbox + proxy + judge + gate<br/>(3个共享Docker镜像: Py / Go / Node+PW)"]
    end

    DOMAIN -->|"插件1: SWE (未来插件2: 材料 / 插件3: 生物)"| CHASSIS
    JUDGE -->|"盲审成绩单 + 失败轨迹 + 摩擦信号"| EVOLVE["新模块 3 · 小样本配方进化器 evolve_recipe<br/>(对标 OpenEvolve + ShinkaEvolve)"]
    EVOLVE -->|"定向变异 + 新颖性去重 + 奥卡姆剪枝"| REC
    EVOLVE -->|"提炼 repo/paper/run 依据卡 (含 model_tier)"| OKS["kb/oks/ (drafts -> wiki 定期减法)"]
    OKS -.->|"ar oks recall"| LOOP
```

---

## 3. 3 个增量新模块工程规格（怎么做才不跑偏）

### 3.1 新模块 1：`internal/domain/`（极薄 `DomainPack` 插件契约）
- **解决痛点**：当前 `agentloop` 和 `judge` 中隐含了 SWE 专属前提（如强制 `solution.patch`、`git apply`、固定 4 阶段），导致扩展其他领域或给强模型松绑时显得僵硬。
- **极简设计**：只暴露 **3 个插槽**：
  1. `Clarifier`（把原始领域目标编译/澄清成可执行规格，如 SWE 反例澄清、材料边界条件检查）；
  2. `Toolkit`（绑定该领域允许的受控工具与无状态静态检查器，通过 `WorkspaceExecutor` 跑在隔离沙盒里）；
  3. `Evaluator`（定义该领域的机器真值检验 + 人类体验/专家裁判插件，如 SWE 单测/E2E、材料物理守恒/误差计算）。
- **第一原则**：SWE 只是 **1 号标准插件**；后续接入材料、生物时只新增插件包，**Go 核心底盘一行不改**。

### 3.2 新模块 2：SWE 意图反例对齐 & 增量活规格 / 摩擦记录模块
- **对标参考**：`Fission-AI/OpenSpec`（增量变更规格 Delta Specs）+ `github/spec-kit`（`/clarify` 显式澄清门禁）。
- **核心机制**：
  1. **反例逼真澄清**：面对模糊需求时，不问冗长问卷，只先抛出 **1 个最小契约 + 2–3 个最容易理解偏差的边界反例**，逼近真实意图；
  2. **双轨评测防累死**：B 线考场侧存放**隐藏完整需求（Hidden Ground-Truth Spec）** 并运行独立 **`User Simulator`**，在批量进化候选配方时自动充当“持答案用户”回答 A 线提问并量化 **意图命中率 / 澄清轮次 / 体验返工（Friction）**；每轮仅抽样 2–3 个真实任务由真人亲自上手体验并校准模拟器偏差；
  3. **增量活规格演化**：支持“改一轮需求、在原有仓库继续体验挑刺”的连续 Delta Spec 迭代，而不只是单次一锤子补丁。

### 3.3 新模块 3：小样本配方进化器（`workers/python/evolve_recipe.py`）
- **对标参考**：`codelion/openevolve` + `SakanaAI/ShinkaEvolve`（样本高效演化）+ `stanfordnlp/dspy`（GEPA）。
- **核心机制（狠做减法，不堆空泛学术概念）**：
  1. **定向归因驱动变异**：只读 `judge`/`gate` 吐出的真实失败轨迹（按 4 类一级归因聚类）与人类/模拟器摩擦信号，提出新的候选配方（修改阶段流转、澄清介入点、模型约束松紧、`experimental_params`）；
  2. **新颖性拒绝去重**：在调度执行前剔除与现有精英库语义/结构重复的无效变异，保住小样本下的宝贵算力；
  3. **奥卡姆防膨胀剪枝**：参照 *Darwin Gödel Machine* 教训，在四维帕累托裁决基础上显式惩罚冗长阶段与多余约束；
  4. **资产沉淀**：经 Mode-2 盲审与对照验证胜出的配方，连同正反实证（含失效边界）写回 `recipes/` 成为团队长期核心资产；同步提炼脱敏经验入 `kb/oks/drafts/`。

---

## 4. 必须兜住的 5 条生产级护栏（补齐早期盲区）

1. **防兜底切模型污染对照账（`fallback_triggered: bool`）**：Colab 32B 断连切 Gemini API 兜底保障可用性，但必须在 `lineage_receipt.json` 与 `task_trial.json` 记录 `fallback_triggered: true`；进入 `ar gate` 正式 A/B 对照统计时自动剥离该样本，防止把混跑成绩算成单一配方或模型的战绩。
2. **失败轨迹 4 类一级归因标签**：所有 `failed` / 返工轨迹必须标记：`intent_gap` / `tool_friction` / `model_reasoning` / `infra_noise`，作为进化器与工具打磨的唯一精准靶心。
3. **3 个共享 Docker 底座镜像**：面向多语言与 E2E 评测只维护 **3 个预构建 Docker 底座镜像**（`Python`、`Go`、`Node + Playwright`），严禁“15 道题建 15 个大镜像”，并明确 Docker 宿主机归属（不在无 Docker 机器空转静默降级）。
4. **OKS 卡片生命周期与减法（`model_tier` + `deprecated`）**：所有依据卡明确来源（`repo:<owner/name>@<sha>` / `paper:<slug>`）与适用模型档位；模型升级或发现旧卡互相打架/导致过约束时，及时标记 `deprecated` 移出活跃 `wiki/`。
5. **双轨松紧与防火墙不变**：日常探索（Mode 1）1–3 题快跑看使用感，正式晋升（Mode 2）才动 15+ 题盲审统计；`ar check-boundaries` 持续守住执行侧与评审侧的单向隔离。
