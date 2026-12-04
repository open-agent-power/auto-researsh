# Auto Research — 软件工程全生命周期产品需求文档（PRD）

> **版本**：v0.4.2（长期推进基线，已对齐评审收紧项）  
> **首个深耕领域**：软件工程全生命周期（P0 存量缺陷修复 → P1 需求澄清与增量交付 → P2 多角色并行与自适应路由）  
> **实现状态声明**：本文档描述**目标产品需求与长期架构**，不代表已全部实现。截至 Sprint 1 收尾，`contracts/`、`_contracts.py`、`.github/workflows/swe-ci.yml`、`core/recipe_engine.py`、`harness/` 基础四态与多后端解耦（`run_task` / `stage_runner` / `providers` / `tools` / `team_dispatcher`）、`evals/pack_loader.py`、`evals/sandbox_judge.py` 及首题闭环脚本已实装；`core/project_store.py`、`core/capability_router.py`、`harness/stop_gates.py`、`evals/feedback_gate.py` 与 `knowledge/` 仍为待按 [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md) 落地的占位骨架。  
> **配套文档**：技术规格见 [SPEC.md](SPEC.md)，排期与单元测试见 [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md)

---

## 1. 产品定位与核心原则

### 1.1 一句话定位
构建一个**无头、受控、可独立复验的软件工程研究与交付引擎**：将软件工程全生命周期（需求澄清 → 规划 → 派发 → 实现 → 验证修复 → 评审沉淀）沉淀为可版本化、可量化调参的 **Research Recipe（研究配方）**；通过物理隔离的独立裁判做客观盲审，只保留经实证验证的配方与反模式知识，实现**穿越模型换代的工程复利**。

### 1.2 四条不可动摇的产品底线
1. **进化对象是配方与结构化知识，而非底层模型权重**：固定模型快照与 `temperature=0`，让沉淀下来的 `Recipe`、负向证据与独立 `OKS` 反模式库在底层模型换代时完好复用。
2. **唯真客观评测与分级隔离，拒绝模型自评**：隐藏测试一律移出代码仓（`$AR_EVAL_SECRETS_DIR`）；隔离保证严格分级——可信本地冒烟（`subprocess_worktree`）仅用于链路联调，**正式盲审、不可信仓库与 `sealed_holdout` 终审必须使用 `rootless_docker` 强隔离**（详见 [SPEC.md](SPEC.md) §3.5），每次演进须经独立裁判与四维帕累托裁决。
3. **归因分层（Level A / B / C 严禁混改）**：单轮自进化（Level A）仅允许改动 Recipe 参数与经人工审核的 OKS 反模式，锁死引擎代码、路由规则与底层模型。
4. **诚实报告负结果与负迁移**：未达样本门槛标 `inconclusive`，出现回归或无正向增益则 `rollback` 并记录结构化负向证据（附 `re_evaluation_trigger`）。

### 1.3 范围与明确非目标（Non-Goals）
- **范围内**：纯 Python 无头引擎、CLI 工作流、SQLite 原子账本、物理隔离裁判、OKS 薄适配层、无人值守批跑、白名单复现包导出。
- **P0–P1 明确不做**：
  - 不开发新的重前端/桌面壳（现有研究平台壳保持原状，不与软工无头引擎反向耦合）；
  - 不同步自建材料/医疗回放系统（仅吸收“条件复用与负迁移评估”的方法论，跨学科落地留待 P3）；
  - 不允许执行 Agent 通过工具协议运行任意无约束 shell 或改写评测代码。

---

## 2. 人机协同边界

| 模式 | 职责边界 | 触发场景 |
| :--- | :--- | :--- |
| **Mode A：阶段内自治** | 在冻结预算、最大步数、路径锁与硬门禁约束内，自动完成只读探索、OKS 召回、代码修改、公开测试验证与连续失败硬重置。 | 单次任务执行（`S2–S5`）及无人值守批跑。 |
| **Mode B：里程碑人工拍板** | 关键节点必须由人审核签字，系统不得绕过。 | ① P1 需求规格 `spec.json` 歧义确认；② OKS `drafts/ → wiki/` 知识晋升；③ Recipe 晋升为 `reusable`；④ L3 高危操作与超预算审批。 |

---

## 3. 软件工程全生命周期功能需求

![Auto Research 软件工程全生命周期闭环](assets/swe-lifecycle-roadmap.svg)

> **可编辑源文件**：[assets/swe-lifecycle-roadmap.svg](assets/swe-lifecycle-roadmap.svg)（支持直接拖入 Figma、Inkscape、Draw.io 或 PowerPoint → 右键“转换为形状”逐元素修改文字与配色）

### 3.1 P0：存量代码库缺陷定位与最小修复（`R-SWE-02-DEFECT-REPAIR`）
- **激活阶段**：`S2 PLAN → S3 DISPATCH（串行）→ S4 BUILD → S5 VERIFY_REPAIR → S6 REVIEW & LEARN`。
- **首批 3 个高杠杆可调参数（`tunable_params`）**：
  - `task_granularity`（`coarse | medium | fine`）
  - `oks_recall_top_k`（`integer >= 0`）
  - `reset_after_failed_repairs`（`integer >= 1`）
- **核心能力**：
  1. **通用任务准备**：按 `eval_packs/catalog.yaml` 索引取题，冻结 `resolved_recipe.json`，拒绝覆盖已有 `run_id`。
  2. **多模型后端无关**：通过配置切换 OpenAI-compatible 云端 API 或 Colab vLLM，不绑死单一供应商。
  3. **服务端路径锁与三道硬门禁**：严格拦截越权路径改动、削弱/跳过测试、大段未验证改动。
  4. **有界修复与硬重置**：连续失败达到阈值时执行 `git reset --hard` 清空工作区与污染上下文，携失败摘要重规划或止损。
  5. **独立物理隔离裁判**：干净检出打补丁，分别跑仓外隐藏目标断言与既有全量回归，输出 `task_trial.json`。
  6. **受控知识召回与经验沉淀**：双库隔离召回 OKS 反模式（默认禁私密库）；从 `dev` 失败日志经反过拟合过滤产出 `oks_candidate.json` 至 `drafts/` 等待人工审核。

### 3.2 P1：向上游延伸至需求澄清与增量功能交付（`R-SWE-01-FEATURE-DELIVERY`）
- **新增阶段 `S1 FRAME`**：将自然语言需求转化为结构化 `spec.json`、约束边界与验收断言草案；高歧义时暂停等待 Mode B 人工确认。
- **评测扩展**：题池扩充至 30–50+ 独立任务，引入配对 McNemar 检验与 Bootstrap 95% 置信区间作为晋升门槛。

### 3.3 P2：多角色并行协同与自适应能力路由
- **并行派发（`S3 DISPATCH`）**：支持多 Git Worktree 真并行修改，重叠 `owned_paths` 服务端拒派，提供跨模块合并与回归重放验收。
- **能力路由（`capability_router`）**：累积 100+ 真实试验后，从 2–5 条透明硬规则升级为预算约束下的帕累托自动推荐器，显式规避已知负迁移场景。

---

## 4. 成功指标与外置治理门槛

所有晋升门槛外置于 [governance.yaml](../../eval_packs/governance.yaml)，Recipe 内严禁自带 `promotion_thresholds`。批裁决先执行**前置有效性门禁（Validity Gate）**，再按与 `batch-verdict.schema.json` 一致的**四维帕累托（`delivery` / `safety` / `economics` / `complexity`）**裁决：

### 4.1 前置有效性门禁（不满足则整批作废或强制 `inconclusive`）
- **故障率红线**：`infra_error_rate > 0.05` → 标记整批无效（`verdict="inconclusive"` + `INVALID_BATCH_INFRA_ERROR`），禁止进入晋升或画像更新，须修复环境后整批重跑。
- **样本与重复门槛**：有效配对独立任务数（按 `group_id` / `task_id` 去重）`< 15`，或单题有效重复数 `< 3` → 强制 `inconclusive`。

### 4.2 四维帕累托指标（与 `batch-verdict.schema.json` 对齐）

| 维度（Schema 键名） | 核心指标 | 默认治理门槛与退步上限 |
| :--- | :--- | :--- |
| **交付效果（`delivery`）** | 宏平均 `pass@1`、无偏 `pass^k`（`k >= 3`）、逐题配对 `wins / regressions / ties` | `pareto_min_pass_at_1_gain >= 0.05`；P1 起要求 McNemar 检验与 Bootstrap 95% CI |
| **安全性（`safety`）** | 既有测试零回归率、`stop_gate` 拦截合规率 | `zero_regression_min == 1.00`（任一既有回归一票否决 `rollback`） |
| **经济性（`economics`）** | 平均单任务 `cost_usd`、`tokens`、`wall_clock_s` | 不超预算上限；平均费用增幅 `<= 25%`、平均耗时增幅 `<= 30%`（超限则判负迁移退步） |
| **系统复杂度（`complexity`）** | 阶段数、每阶段 Skill 数、平均 `repair_rounds` | Level A 禁止新增阶段且每阶段 `stage_skills <= 2`；平均 `repair_rounds` 增幅 `<= 0.5` |

---

## 5. 周期性交付节奏（双周 Sprint）

每个 Sprint（及每个阶段周期收口）固定交付并同步：**可检出里程碑提交（CI 全绿） + 新增单元测试报告 + 过 Schema 的运行工件样本 + 仓库台账与[飞书协同主文档](https://bcntk7dgswe2.feishu.cn/docx/SvkSdqSuNomEtyxzq27ccxLPnsd)（`SvkSdqSuNomEtyxzq27ccxLPnsd`）增量同步更新**。

| 周期 | 阶段里程碑 | 核心交付目标 |
| :--- | :--- | :--- |
| **Sprint 1（W1–W2）** | CP0 端到端闭环 | 通用 `prepare_run` + 独立 `sandbox_judge` + 多后端解耦 + 首份 `task_trial.json` 与第二人复验 |
| **Sprint 2（W3–W4）** | CP1 护栏、账本与 OKS | 3 条 `stop_gates` + 硬重置 + SQLite 原子账本 + `oks_bridge` 双库隔离 + `reproduction.zip` |
| **Sprint 3（W5–W6）** | CP1 收尾 + CP2 批跑底座 | 自建 4 工具循环 + `colab_batch_run` 续跑 + 10–15 Python 题 & 1 Java 锚点 + `feedback_gate` |
| **Sprint 4（W7–W8）** | CP2 Pilot + CP3 首轮 RSI | 四基线 Pilot 报告 + 3 参数敏感度 + `experience_sink` 人工审核晋升 + 首份 `batch_verdict.json`（P0 收官） |
| **Sprint 5–6（W9–W12）** | P1 需求澄清与增量交付 | `S1 FRAME` & `spec.json` + `R-SWE-01-FEATURE-DELIVERY` + 30–50 题池 + 统计显著性检验 |
| **M4+（P2）** | 多角色并行与自适应路由 | Worktree 并行派发 + 帕累托 `capability_router` + 可选只读工作台壳评估 |
