# Auto Research 核心架构收敛书（v1.4 · 四层分工、双闭环 RSI 与可插拔底盘）

> **文档状态**：`Active Architecture v1.4`（2026-12-06 对齐定版）。明确区分 **已落地封板的 Go 底盘**、**R1 已落地的 `internal/domain/` 插件骨架** 与 **接下来持续打穿的新增量（`Next / Proposed`）**，不再继续叠厚底层工具。
>
> **唯一代码主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：`main`  
> **核心原则**：[核心原则、双轨松紧与解耦红线（v1.2）](principles.md)  
> **配套分工与滚动主线**：[分工、主线任务与滚动推进（v1.4）](execution-and-division.md)  
> **参考仓与依据清单**：[开源复用、本地参考仓与论文清单（v1.1）](reuse-catalog.md)

---

## 1. 产品定位与第一性原理

### 1.1 一句话定位
- **架构一句话**：**以“Go 硬底座”负责确定性执行、隔离与盲审，以“Python 软智能”负责低频反思、统计与经验进化，以“TypeScript 前端”在 R3+ 负责只读可视化，三者通过 JSON Schema 契约与 `runs/` 工件目录严格解耦，构成“内循环执行 + 外循环进化（RSI）”的双闭环系统。**
- **长期护城河（North Star）**：**领域无关的可插拔 Go 底盘（Chassis）+ 经过实证进化沉淀的配方资产库（Recipes + OKS）**。
- **一号旗舰实战主线（先打穿，再扩领域）**：攻克**软件工程（SWE）真实闭环科研**——解决「**人类一开始说不清自己到底要什么 → 反例意图对齐与活规格 → 最小可用构建 → 人类体验挑刺（摩擦信号） → 小样本配方自我进化**」。后续扩展至**材料、生物**等科研领域时，**零改 Go 底盘，只换 `DomainPack` 插件**。

### 1.2 核心第一性原理（对照业界成熟实践校准）
1. **底盘可插拔，防止“拐杖变牢笼（Crutch-to-Cage）”**：对标 `DeepSeek Harness (dsh)` 与 `OpenHands SDK`，弱模型需要强护栏（拐杖），但把流程和工具写死在内核会成为强模型与跨学科任务的牢笼。约束松紧与阶段流转必须由 **Recipe（配方）** 动态驱动，而不是硬编码进 Go 内核。
2. **用少量原子工具做减法，靠事件流解决长程失忆**：砍掉臃肿工具集只留极简 ACI 原语 + 无状态 CLI 检查；用不可变事件流（Event Log）+ 严格静态前缀（Prefix Cache）保持长程状态与成本可控。
3. **活规格对齐人类意图，双层反馈替代纯粹真人消耗**：对标 `OpenSpec`（增量 Delta Spec）+ `GitHub Spec Kit`（`/clarify` 显式门禁），在编码前先用极简反例把模糊需求钉准；批量进化期由考场侧 **`User Simulator`（持隐藏完整需求）** 自动应答并量化意图命中与返工轮次，每轮仅抽样交由真人体验校准手感。
4. **物理隔离盲审防 Goodhart 作弊，奥卡姆剪枝防配方膨胀**：对标 *AlphaEvolve* / *ShinkaEvolve* / *Darwin Gödel Machine* 的核心教训——严防刷单测作弊、严防兜底切模型污染对照账、严防演化过程代码与配方越改越臃肿（复杂度剪枝 + 四维帕累托）。

---

## 2. 四层核心架构、Go-Python 低频解耦与内外双循环

### 2.1 四层分工（为什么这么切）

| 架构层 | 核心技术栈 | 负责模块 | 设计依据 |
| :--- | :--- | :--- | :--- |
| **1. 确定性硬底座（Harness & 裁判）** | **Go** + SQLite WAL + Docker | `contracts`、`store`、`recipe`、`domain`、`scheduler`、`agentloop` + `aci` + `stopgates`、`sandbox` + `proxy`、`judge` + `gate`、`evalpack`、`oks`（本地账本/检索）、R3+ `api` | 原生高并发管理多 Worktree 树搜索、毫秒级超时熔断、强类型保证长链路状态机不跑飞 |
| **2. 软智能与进化层（低频 RSI 大脑）** | **Python** | `eval_stats.py`（McNemar / Bootstrap）、`reflect_gepa_sim.py` / `evolve_recipe.py`（归因反思与小样本演化）、OKS 草稿提炼、R5 `train_rft_lora.py` | 统计检验、演化搜索、向量检索与微调生态均为 Python 第一公民，离线迭代最快 |
| **3. 推理与算力层** | **vLLM** (Colab A100/H100) + **Gemini API** | 本地/远程托管 `Qwen2.5-Coder-32B-AWQ`（开 Prefix Caching）+ `endpoints` 动态热更新与掉线切 Gemini 兜底 | OpenAI 兼容 HTTP 屏蔽底层差异，兼顾低成本批量评测与高可用兜底 |
| **4. 可视化展示层（R3/M4+ 挂接）** | **TypeScript** (`frontend/` + X6) | 消费 Go `internal/api`（HTTP/SSE）只读展示树搜索/事件流回放、四维帕累托前沿与 Mode B 审批 | 复用既有前端资产，严格不耦合核心执行与盲审业务逻辑 |

### 2.2 Go ↔ Python 低频解耦铁律（严禁 Agent 每步跨语言 IPC）
- **高频内循环 100% 留在 Go**：`scheduler → agentloop → stopgates → aci → sandbox → store` 全程纯 Go 闭环（零跨进程通信开销），`agentloop` 直接调用 vLLM / Gemini OpenAI 兼容 HTTP 接口。
- **全系统三大唯一耦合面**：
  1. **数据契约（`contracts/*.schema.json`）**：8 份 v0.4 冻结 Schema + SHA-256 核验（含 `experimental_params` 扩展槽）；
  2. **工件目录（`runs/<run_id>/`）**：文件级异步解耦——Go 跑完执行与盲审后落盘，Python 仅离线读取轨迹、`task_trial.json` 与 `batch_verdict.json` 做检验和进化；
  3. **Go 内部 4 接口隔离**：`store.Store`（事件账本）、`recipe`（冻结配方）、`contracts.WorkspaceExecutor`（屏蔽本地与 Docker 沙盒差异）、`domain.DomainPack`（屏蔽 SWE 与未来材料/生物差异）。

### 2.3 内外双循环数据流
1. **内循环（100% 由 Go + Docker + vLLM 驱动）**：加载冻结 `Recipe` 与 `DomainPack` → `Clarifier` 反例对齐生成 `DeltaSpec` → `scheduler` 并发多 Worktree 树搜索（过 `stopgates` 写入 SQLite WAL）→ 产出结果交付无网 `sandbox` / `judge` 盲审，由 `gate` 算出四维帕累托与 `batch_verdict.json`。
2. **外循环（由 Python 离线低频驱动）**：`eval_stats.py` 剥离 `fallback_triggered` 与 `infra_noise` 样本后做 McNemar / Bootstrap 显著性检验 → `evolve_recipe.py` / `reflect_gepa_sim.py` 读取 4 类失败归因与摩擦信号生成候选 `Recipe`（并提炼 OKS 草稿卡）→ 冻结后投入下一轮内循环验证。

---

## 3. 仓库实现现状 vs 下一阶段增量边界

### 3.1 已落地基盘与 R1 契约骨架（`Implemented on main`）
当前 `internal/` 已有 **14 个 Go 核心包**、3 个 CLI 入口（`cmd/ar`、`cmd/ar-solve`、`cmd/ar-aci`）以及 Python 外环脚本（`eval_stats.py`、`reflect_gepa_sim.py`、`train_rft_lora.py`），**工程底座已足够扎实，不再盲目加厚**：

| 层级 | 已落地模块 | 核心能力 |
| :--- | :--- | :--- |
| **契约与工件** | `contracts/`、`internal/contracts` | 8 份 v0.4 Schema（含 `experimental_params` 扩展槽）、`WorkspaceExecutor` 统一执行接口、5 条跨文件 SHA-256 核验 |
| **领域插件契约（R1）** | `internal/domain` | `DomainPack`（`Clarifier` / `Toolkit` / `Evaluator`）与并发安全 `Registry`、SWE 1 号插件骨架、不可变 `DeltaSpec`、`UserSimulator` 与 `FrictionRecord` 接口、4 类失败归因与 `FilterFormalTrials`（剥离 `fallback_triggered` / `infra_noise`） |
| **持久化与配方** | `internal/store`、`internal/recipe` | `FileStore` / SQLite WAL 原子账本（`RESERVED` → `UNKNOWN_PENDING` 冻结 + 全局熔断）、配方冻结与 6 原语映射 |
| **纯 Go 执行内环** | `internal/agentloop`、`internal/aci`、`internal/stopgates`、`internal/scheduler` | 直连 vLLM / Gemini OpenAI HTTP（含 SSE/重试/工具调用容错）、Prefix-Cache 拼接、3 道硬门禁与 `git clean -fdx`、多 Worktree + 独立 `GOCACHE/TMPDIR` + `SWE-Search` |
| **考场、盲审与统计** | `internal/sandbox`、`internal/proxy`、`internal/judge`、`internal/gate`、`internal/evalpack`、`workers/python/eval_stats.py` | 标准强化 Docker（`--network=none --read-only --user`）、外置 Egress 代理、Python/Go/Node 多语言隔离盲审、Group Split 防泄漏、四维帕累托 + McNemar/Bootstrap 裁决 |
| **本地记忆与外环** | `internal/oks`、`kb/oks/`、`workers/python/reflect_gepa_sim.py` | 冷热三层 OKS 资料库（`drafts/→wiki/` + `dir_sha256` 快照）、DSPy GEPA / AWM / ExpeL 反思雏形 |

### 3.2 接下来重点打通的新增量（`Next / Proposed`）
直接在 `internal/domain/` 与既有封板底盘之上打通“SWE 真实闭环 → 持续产出更强 Recipe 资产”：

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

## 4. 3 个增量新模块工程规格（怎么做才不跑偏）

### 4.1 模块 1：`internal/domain/`（`DomainPack` 插件契约 — R1 骨架已落地）
- **解决痛点**：避免 `agentloop` 和 `judge` 硬编码 SWE 专属前提，导致扩展其他领域或给强模型松绑时僵硬。
- **极简设计**：只暴露 **3 个插槽**：
  1. `Clarifier`（把原始领域目标澄清为不可变增量 `DeltaSpec`，支持 1–3 个边界反例探针）；
  2. `Toolkit`（声明受控工具集、无状态 CLI 验证命令与 3 个共享 Docker 底座镜像规格）；
  3. `Evaluator`（结合机器真值与 `FrictionRecord` 产出 4 类失败归因与 `ValidForFormalComparison()` 过滤结果）。
- **第一原则**：SWE 只是 **1 号标准插件（`SWEPack`）**；后续接入材料、生物时只新增插件包，**Go 核心底盘一行不改**。

### 4.2 模块 2：SWE 意图反例对齐 & 增量活规格 / 摩擦记录（Track A/B 实跑接入中）
- **对标参考**：`Fission-AI/OpenSpec`（增量变更规格 Delta Specs）+ `github/spec-kit`（`/clarify` 显式澄清门禁）。
- **核心机制**：
  1. **反例逼真澄清**：面对模糊需求时，不问冗长问卷，只先抛出 **1 个最小契约 + 1–3 个最容易理解偏差的边界反例**，逼近真实意图；
  2. **双轨评测防累死**：B 线考场侧存放**隐藏完整需求（Hidden Ground-Truth Spec）** 并运行独立 **`User Simulator`**，在批量进化候选配方时自动充当“持答案用户”回答 A 线提问并量化 **意图命中率 / 澄清轮次 / 体验返工（Friction）**；每轮仅抽样 2–3 个真实任务由真人亲自上手体验并校准模拟器偏差；
  3. **增量活规格演化**：支持“改一轮需求、在原有仓库继续体验挑刺”的连续 `DeltaSpec` 迭代，而不只是单次一锤子补丁。

### 4.3 模块 3：小样本配方进化器（`workers/python/evolve_recipe.py` — R2 主力）
- **对标参考**：`codelion/openevolve` + `SakanaAI/ShinkaEvolve`（样本高效演化）+ `stanfordnlp/dspy`（GEPA）。
- **核心机制（狠做减法，不堆空泛学术概念）**：
  1. **定向归因驱动变异**：只读 `judge`/`gate` 吐出的真实失败轨迹（按 4 类一级归因聚类）与人类/模拟器摩擦信号，提出新的候选配方（修改阶段流转、澄清介入点、模型约束松紧、`experimental_params`）；
  2. **新颖性拒绝去重**：在调度执行前剔除与现有精英库语义/结构重复的无效变异，保住小样本下的宝贵算力；
  3. **奥卡姆防膨胀剪枝**：参照 *Darwin Gödel Machine* 教训，在四维帕累托裁决基础上显式惩罚冗长阶段与多余约束；
  4. **资产沉淀**：经 Mode-2 盲审与对照验证胜出的配方，连同正反实证（含失效边界）写回 `recipes/` 成为团队长期核心资产；同步提炼脱敏经验入 `kb/oks/drafts/`。

---

## 5. 必须兜住的 5 条生产级护栏（补齐早期盲区）

1. **防兜底切模型污染对照账（`fallback_triggered: bool`）**：Colab 32B 断连切 Gemini API 兜底保障可用性，但必须在 `lineage_receipt.json` 与 `task_trial.json` 记录 `fallback_triggered: true`；进入 `ar gate` 正式 A/B 对照统计时自动剥离该样本，防止把混跑成绩算成单一配方或模型的战绩。
2. **失败轨迹 4 类一级归因标签**：所有 `failed` / 返工轨迹必须标记：`intent_gap` / `tool_friction` / `model_reasoning` / `infra_noise`，作为进化器与工具打磨的唯一精准靶心。
3. **3 个共享 Docker 底座镜像**：面向多语言与 E2E 评测只维护 **3 个预构建 Docker 底座镜像**（`Python`、`Go`、`Node + Playwright`），严禁“15 道题建 15 个大镜像”，并明确 Docker 宿主机归属（不在无 Docker 机器空转静默降级）。
4. **OKS 卡片生命周期与减法（`model_tier` + `deprecated`）**：所有依据卡明确来源（`repo:<owner/name>@<sha>` / `paper:<slug>`）与适用模型档位；模型升级或发现旧卡互相打架/导致过约束时，及时标记 `deprecated` 移出活跃 `wiki/`。
5. **双轨松紧与防火墙不变**：日常探索（Mode 1）1–3 题快跑看使用感，正式晋升（Mode 2）才动 15+ 题盲审统计；`ar check-boundaries` 持续守住执行侧与评审侧的单向隔离。
