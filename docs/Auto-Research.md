# Auto Research 项目核心文档（v0.4 唯一总纲）

> **文档状态**：正式唯一主文档（Single Source of Truth，取代此前全部零散规划稿与 `v0.3` 蓝图）  
> **更新日期**：2026 年 11 月 24 日  
> **核心共建**：李昱鹏 & 陈向东（依托太原理工大学实验室）  
> **定位**：一份同时覆盖**项目理念、架构设计、代码级模块规范、精简无 Bug 契约、算力安全方案、评测纪律与 2 人开工排期**的单一权威文档。后续编码、协作对齐与阶段汇报全部以本文为准。

---

## 一、项目总纲：做什么、守什么底线、先打哪一仗

### 1.1 一句话定位
- **直白版**：把成熟的计算机实验与软件工程工作流沉淀成可版本化的**研究配方（Research Recipe）**，由纯无头（Headless）受控执行引擎自动派发 Agent 执行、由物理隔离的独立裁判做客观盲审、再根据实测证据受控迭代配方；人的角色收敛为**输入课题、提供私密数据、关键节点把关**。
- **学术版**：以 `Research Recipe` 为核心认知复利资产、以无头受控执行底座（Headless Harness）为载体、以独立可验证评测（Open Agent Evals）为唯真判据、以严格控变量的双层递归改进（Bi-Level RSI）为演进机制的**通用研究知识台**。

### 1.2 五条不可动摇的核心底线
1. **进化对象是“配方与结构化知识”，不是底层模型权重**：模型会持续更迭，经过实验验证沉淀下来的 `Recipe`、正/负向边界证据与 `OKS` 反模式才是跨模型复利资产。
2. **唯真客观评测，坚决拒绝模型自评**：每一次配方迭代必须由独立隔离裁判跑隐藏测试裁决——无严重回归且实现四维帕累托改进才 `keep`，否则 `rollback` 并记录负向证据。
3. **归因分层铁律（Level A / B / C 严禁混改）**：
   - **Level A（Recipe 与知识优化）**：改配方策略、适用边界、抽象反馈分支、经审核的 `OKS anti-pattern` —— **P0 阶段唯一允许在单轮 RSI 中变动的对象**；
   - **Level B（执行与路由策略优化）**：`capability_router` 规则、模型绑定策略、Skill 路由超参 —— P0 阶段锁定版本，不与 Level A 混改；
   - **Level C（系统架构变更）**：状态机、工具层、沙箱与评测设施 —— 仅作为里程碑大版本变更，绝不混入单轮对比实验。
4. **数据分层与物理隔离**：公开通用资产与实验室私密数据物理隔离；隐藏测试断言物理移出代码仓，杜绝 Agent 通过 `grep` 或读目录作弊。
5. **先打穿一个闭环，绝不贪大摊子**：在单一高反馈场景（软件工程存量缺陷修复）跑出可独立复验的 `Recipe v2 > v1` 证据前，不开发前端重壳，不提前混入多学科杂项。

### 1.3 四大长期收益与五大工程决策映射
项目前期坚持的所有克制与硬约束，都是为了用最小工程代价，提前建立起未来 1–2 年的核心壁垒：
1. **穿越模型周期的复利资产**：自建 4 原子工具极简循环、三层解耦 Recipe 与独立维护 OKS，保证底层模型无论如何换代，已验证的配方知识、结构化负向证据、反模式库（`wiki/anti-pattern`）与模型能力画像全部完好复用。
2. **2 个人跑出科研级证据壁垒**：利用 Colab A100 24 小时无状态 vLLM 算力池 + 物理隔离裁判，持续产出带 `pass@1`、`pass^k`、零回归率、四维帕累托曲线与 `reproduction.zip` 完整溯源链的硬核实验数据（科研背书、开源与高含金量竞赛的降维打击）。
3. **极低的跨领域迁移成本**：无头纯 Python 引擎 + CP2 100% Python 任务池直接对齐科研生态；未来切入实验室材料、医疗等自动化科研时，`core/ / knowledge/ / evals/` 几乎零改动，只需插拔 `harness/` 的工具集与领域 `recipes/ + eval_packs/`。
4. **把“交付稳定性”做成最硬卖点**：服务端 `Owned-Paths` 路径锁、`stop_gates` 禁削弱测试、连续失败强制 `git reset --hard` 清空污染上下文，直击当前 Coding Agent “越改越烂、顺手删测试、改坏无关文件”三大顽疾。

| 核心决策（已拍板） | 解决的当下工程卡点 | 为终极目标提供的底层支撑 |
| :--- | :--- | :--- |
| **1. 4 个纯 Python 原子工具自建循环** | 摆脱黑盒 CLI 限制，无缝直连云端 API 与 Colab vLLM | 支撑“配方参数代码级控制”（让 `task_granularity`、`reset_after_failed_repairs` 与 L1/L2 权限真正落地，未来只需插拔工具函数） |
| **2. Colab A100 算力 + 物理隔离裁判** | 绕开 Colab 原生无 Docker 限制，消除手动跑测 N=1 困境 | 支撑“可信的 RSI 进化飞轮”（物理隔离 `$AR_EVAL_SECRETS_DIR`，24h 批跑提供多轮重复证据） |
| **3. OKS 独立依赖维护 + `drafts/` 人工审核** | 避免单仓吞并知识工具，防止脏日志污染知识库 | 支撑“跨任务持续学习与触类旁通”（沉淀高信噪比反模式，在 `kb_public/` 与 `kb_private/` 隔离召回） |
| **4. CP2 全选 Python + 保留 1 个 Java 17 锚点** | 消除多语言环境配置内耗，快速扩充至 10–15 题 | 支撑“跨仓库泛化与科研扩展”（Group Split 测泛化，Java 锚点倒逼语言无关，Python 无缝对接材料/医疗科研） |
| **5. v0.4 8 份精简冻结契约 + 单仓防火墙 + A/B 并行** | 消除 v0.3 混表 Bug 与 2 人并行开发阻塞/版本漂移 | 支撑“通用研究工作台演进”（无头底座跑实后，未来套任意极简 Web/桌面壳均稳如磐石） |

### 1.4 人机协同边界（Mode A + Mode B）
- **阶段内自治（Mode A）**：在预算上限、最大步数与 L1/L2 沙箱权限内，由无头引擎自动完成只读探索、OKS 召回、代码修改、测试验证与连续失败硬重置。
- **里程碑拍板（Mode B）**：在问题边界确认（P1+ Problem Framing）、L3 高危操作（推主干/删数据/超预算）、OKS `drafts/ → wiki/` 知识晋升、以及 `reusable` 配方发布时，强制由人工拍板。

### 1.5 验证阶梯（P0–P3）
| 阶段 | 验证目标 | 可宣称的成果边界 |
| :--- | :--- | :--- |
| **P0（当前主战场）** | **存量代码库缺陷定位与最小修复**（`R-SWE-02-DEFECT-REPAIR`） | 证明软件维护任务的自主受控执行闭环与配方迭代有效性 |
| **P1** | 需求理解（Problem Framing）到增量功能交付 | 证明从自然语言需求到代码+测试交付的端到端能力 |
| **P2** | 跨模块改造与并行 Git Worktree 协同 | 证明多角色并行执行与冲突治理能力 |
| **P3（科研扩展）** | 保持底层引擎不变，插拔学科配方与工具，接入**实验室材料/医疗自动化科研** | 证明跨领域通用研究台能力，沉淀实验室真实课题成果与背书 |

### 1.6 历史五仓最终处置方案（彻底统一口径）
| 仓库 | v0.4 最终处置 | 明确理由 |
| :--- | :--- | :--- |
| **`auto-research`（新主仓）** | **唯一主力开发仓**（纯 Python 无头单仓） | 集中 2 人全部精力，本地开发与 Colab A100 批跑共用同一套代码与 `pip install -e .` |
| **`open-knowledge-studio` (OKS)** | **保持独立开源维护与发版，绝不归档**；新仓在 `pyproject.toml` 锁版本依赖 | 保留手里最成熟、最干净的独立 MIT 资产，新仓只在 `knowledge/` 维护轻量适配层 |
| **`Adaptive-Agent-Workflow` (AAW)** | 吸收确定性 Skill 路由、4 字段派发契约与 Stop Gates 后，**原仓归档** | 脱离宿主 Hook 限制，避免双头维护 |
| **`open-agent-evals`** | 将 `catalog.yaml` 规范、校验器与 Java 17 样例迁入 `eval_packs/`；**隐藏测试移至外部 `$AR_EVAL_SECRETS_DIR`** | 兼顾单仓效率与裁判物理防作弊隔离 |
| **`auto-research-agentarts`** | **按需分步抽取**（先抽最小 SQLite 账本、原子预算与 `reconcile`，不一次性硬搬 499 次历史胶水）；稳定后归档 | 避免第 1 周被历史耦合代码拖死 |
| **`mastra-desktop`** | **暂冻结保留，阶段 0–1 绝不碰 Electron 前端** | 避免陷入前端/跨进程胶水黑洞且无法进 Colab 批跑；待无头引擎跑出真成果后再评估是否作展示壳 |

---

## 二、总体架构：4 大子系统 × 11 个模块与三大红线

### 2.1 新单仓目录结构、技术栈基线与外部隔离挂载
- **工程技术栈基线**：`Python 3.11+`、`jsonschema`（Draft 2020-12）+ `pydantic v2`、`pytest`、`git >= 2.30`、`openai` / `google-genai` SDK；运行产物目录 `runs/` 与本地数据库 `.autoresearch/` 必须列入 `.gitignore` 严禁提交。

```text
auto-research/                      # 唯一主力无头单仓 (pip install -e .)
├── pyproject.toml                  # 锁定依赖（含独立依赖 open-knowledge-studio）与 CLI 入口
├── .gitignore                      # 强制忽略 runs/、.autoresearch/、*.sqlite、密钥与临时目录
├── contracts/                      # 唯一公共契约层（7 份业务契约 + 1 份溯源收据 = 8 份冻结 Schema）
│   ├── recipe.schema.json
│   ├── resolved-recipe.schema.json
│   ├── dispatch-contract.schema.json
│   ├── oks-recall.schema.json
│   ├── oks-candidate.schema.json
│   ├── task-trial.schema.json
│   ├── batch-verdict.schema.json
│   └── lineage-receipt.schema.json
├── recipes/                        # 领域研究配方资产库
│   └── swe/R-SWE-02-DEFECT-REPAIR.json
├── skills/                         # 原子操作指南（自然语言操作规范归此处，严禁塞进 Recipe）
├── eval_packs/                     # 公开评测元数据、治理门槛与方法本体（严禁放隐藏测试断言）
│   ├── catalog.yaml                # 任务索引（含 split 与防泄漏 group_id）
│   ├── governance.yaml             # 外置晋升/回退裁决门槛（开跑前锁定，Recipe 内严禁自带门槛）
│   ├── methods/                    # 可跨配方复用的专业方法本体
│   ├── models/                     # 实测生成的模型 Capability Profiles
│   ├── smoke/
│   ├── dev/
│   └── validation/                 # 仅含题目描述与公开基线，隐藏测试在外挂目录
├── src/autoresearch/
│   ├── core/                       # 子系统 1：控制、配方与账本
│   │   ├── project_store.py        # M1.1 SQLite 账本、原子预算、幂等、reconcile
│   │   ├── recipe_engine.py        # M1.2 三层 Recipe 校验与冻结为 ResolvedRecipe
│   │   └── capability_router.py    # M1.3 模型能力画像 -> 阶段模型映射 & 参数微调
│   ├── knowledge/                  # 子系统 2：OKS 独立依赖薄适配层
│   │   ├── oks_bridge.py           # M2.1 双库挂载、快照锁定、反模式优先受控召回
│   │   └── experience_sink.py      # M2.2 反过拟合过滤 -> 沉淀 Candidate 至 drafts/
│   ├── harness/                    # 子系统 3：无头受控执行引擎
│   │   ├── tools.py                # 底层 4 原子工具 (read_file/search_code/apply_edit/run_shell)
│   │   ├── stage_runner.py         # M3.1 有界 4 态状态机 + 达阈硬重置 + EventStream
│   │   ├── team_dispatcher.py      # M3.2 4 字段契约 + 服务端 Owned-Paths 路径锁
│   │   └── stop_gates.py           # M3.3 3 条代码级硬门禁（非零码拦截）
│   └── evals/                      # 子系统 4：物理隔离裁判与外环裁决
│       ├── pack_loader.py          # M4.1 兼容 catalog.yaml，四层切分与 Group Split
│       ├── sandbox_judge.py        # M4.2 干净目录/容器打 diff 跑隐藏测试 + Colab 批跑入口
│       └── feedback_gate.py        # M4.3 四维帕累托对比、画像更新、Keep/Rollback 裁决
├── scripts/
│   ├── check_imports.py            # CI 单向依赖防火墙脚本
│   ├── validate_contracts.py       # 契约合规校验脚本
│   └── colab_batch_run.py          # Colab A100 24h 无人值守批跑入口
├── runs/                           # [gitignored] 本地每次运行的标准工件目录 runs/<run_id>/
└── tests/                          # 单元测试、契约测试、依赖防火墙测试

# === 以下两类敏感目录严禁入仓，物理置于仓外并通过环境变量只读/受控挂载 ===
# $AR_EVAL_SECRETS_DIR/
#   ├── validation/                 # validation 集隐藏测试断言
#   └── sealed_holdout/             # 终审封存集隐藏测试断言（调优期开发者与 AI 均严禁查看）
# $AR_OKS_DIR/
#   ├── kb_public/                  # 公开规范与 wiki/anti-pattern
#   ├── kb_private/                 # 实验室私密知识（永不外发云端）
#   └── drafts/                     # 待人工审核的 Candidate 提案
```

### 2.2 五类资产单一事实源（逻辑 SSOT）
单仓开发不等于资产混放。五类资产严格保持**逻辑所有权隔离，互相只按 `asset_id + version + content_sha256` 引用，绝不复制全文**：

| 资产类别 | 存储边界（SSOT） | 核心职责 | 强制边界约束 |
| :--- | :--- | :--- | :--- |
| **Research Recipe** | `recipes/` + `core/M1.2` | 研究策略、适用条件、正负向证据、结构化反馈分支与可调参数 | 只引用 Method / Skill 哈希，不塞长篇 Prompt，不含晋升门槛 |
| **Method Asset** | `eval_packs/methods/` + `evals/` | 跨配方复用的专业方法本体与适用边界 | 新方法先建资产登记，再由 Recipe 引用 |
| **Skill & Dispatch** | `skills/` + `harness/M3.2` | 原子操作说明、确定性能力路由与 4 字段派发契约 | 每阶段最多挂载 2 个 Skill，不越权操纵底层沙箱 |
| **Eval Pack & Governance** | `eval_packs/` + `$AR_EVAL_SECRETS_DIR` | 冻结任务、外置裁决门槛 `governance.yaml`、隐藏测试与模型画像 | 对 `harness/` 物理隔离且只读，严禁执行层读取或篡改 |
| **OKS Wiki & Drafts** | `$AR_OKS_DIR` + `knowledge/` | 人工审核的长期知识/反模式（`wiki/`）与待审提案（`drafts/`） | 公开/私密物理隔离，自动沉淀必须经人工审核方可晋升 |

### 2.3 数据闭环全景
```text
[$AR_OKS_DIR] ──(M2.1 受控召回)──► [M1.2+M1.3 冻结 ResolvedRecipe]
      ▲                                       │
      │ (M2.2 失败归因写 drafts/              ▼
      │  人工审核晋升 wiki/)        [harness/ M3.1-M3.3 无头执行]
      │                               仅在干净目录 A 运行 4 原子工具
      │                               严禁接触隐藏测试，仅产出 solution.patch + trace.jsonl
      │                                       │
      │                                       ▼ (单向工件交接，绝不互相 import)
      │                            [evals/ M4.1-M4.2 物理隔离裁判]
      │                               在全新目录 B 打 patch + 挂载 $AR_EVAL_SECRETS_DIR
      │                               产出 task_trial.json
      │                                       │
      └───────────(M4.3 聚合裁决)◄────────────┘
                    产出 batch_verdict.json (keep / rollback / inconclusive)
                    ├─ 更新 eval_packs/models/ Capability Profile (回馈 M1.3)
                    └─ 写入 M1.1 project_store 不可变收据链
```

### 2.4 必须死守的三大隔离红线
1. **单向依赖防火墙（`scripts/check_imports.py` 自动检查）**：
   - `contracts/` 是唯一公共契约层；
   - **`harness/` 严禁 `import evals/` 的任何模块**，两者只能通过纯净工件文件（`solution.patch`、`trace.jsonl`、JSON 收据）单向移交；
   - `evals/` 严禁直写 `core/` 的 SQLite 账本，只吐出不可变评测 JSON，由 `M1.1 project_store` 单向汇总登记。
2. **敏感数据与隐藏测试绝不入仓**：
   - `validation/` 与 `sealed_holdout/` 的隐藏测试断言全部统一存放在外部 `$AR_EVAL_SECRETS_DIR`，裁判按 `--split` 自动映射只读挂载；
   - `kb_private/` 绝不入仓、绝不外发公网大模型。
3. **无自引用哈希与只追加账本**：
   - 同仓互相引用资产（如 Recipe 引用 Method 或 Skill）统一采用 **`asset_id + version + content_sha256`（文件内容哈希）**，彻底消除“提交前无法预知同仓 `repo_commit_sha`”的死循环；`repo_commit_sha` 仅在运行时的 `lineage_receipt.json` 中记录；
   - SQLite 账本严禁覆盖或清空历史记录，每次运行必须新开 `run_id`，中断统一走 `reconcile` 幂等核对。

---

## 三、核心模块代码级设计（4 子系统 × 11 模块 + 4 原子工具）

### 3.1 子系统 1：`core/`（控制、配方与账本）

#### `M1.1 project_store`（项目账本与幂等恢复）
- **职责**：管理项目元数据、SQLite 原子预算预留（失败也记账，绝不重置）、请求幂等键（`request_id`）、崩溃后窄命令 `reconcile` 核对、以及只导出白名单字段的独立复现包 `reproduction.zip`。
- **关键数据表**：`Project`（记录 `project_id, goal, domain, active_recipe_ref`）、`Run`（记录 `run_id, recipe_content_sha256, resolved_params_json, stage_model_map_json, oks_snapshot_ref, budget_limit, budget_used, status`）、`Action`（幂等记录每步输入/输出哈希与工件路径）。
- **落地节奏**：CP0 先用极简 JSONL/SQLite 记账跑通，CP1 从 `auto-research-agentarts` 精准抽取成熟事务账本与 `reconcile`。

#### `M1.2 recipe_engine`（三层解耦配方引擎）
- **职责**：纯确定性代码（零 LLM 调用）。加载源 `Recipe` → 校验 `recipe.schema.json` → 合并 `M1.3` 路由结果 → 冻结为带 `SHA-256` 的不可变 `ResolvedRecipe`。
- **三层解耦结构**：
  - **Layer 1（Recipe Knowledge）**：问题声明、决策边界、Method 引用（`asset_id + content_sha256`）、适用谓词、正向证据、**结构化负向证据**（含 `failure_pattern`、`root_cause_summary`、`evidence_run_refs`、`environmental_snapshot` 及 **`re_evaluation_trigger` 重评触发器**，避免把旧模型局限写死为永久禁令）、结构化反馈分支；
  - **Layer 2（Execution Intent，宿主无关）**：逻辑阶段序列（`plan → build → verify_repair → review`）、只读探索要求、隔离与盲审意图、失败重置意图；
  - **Layer 3（Runtime Binding，由 `ResolvedRecipe` 承载）**：目标适配器、可调参数最终取值、`stage_model_map`、`stage_skills`（每阶段 `<= 2` 个）与预算/步数硬护栏。
- **正交双维成熟度与门槛外置**：
  - 维度 1 **Evidence Maturity**：`experimental` → `validated`（`validation` 集帕累托过关）→ `reusable`（外部 `sealed_holdout` 终审通过 + 正负向证据齐全 + 人工批准）→ `deprecated`；
  - 维度 2 **Adaptation Capability**：`static` → `conditional`（含确定性反馈分支/硬重置）→ `adaptive`（接入能力画像路由）。
  - **硬铁律**：`Recipe` 内**绝不包含 `promotion_thresholds`**，晋升标尺全部归口 `evals/` 治理配置并在开跑前锁死；**严禁把长篇自然语言 Prompt 塞进 Recipe**（操作细节全放 `skills/`）。
- **首批开放的 3 个硬参数**：`task_granularity`（`coarse | medium | fine`）、`oks_recall_top_k`（默认 `3`）、`reset_after_failed_repairs`（默认 `2`）。

#### `M1.3 capability_router`（模型能力映射与参数控制器）
- **职责**：读取 `eval_packs/models/` 沉淀的实测 `Capability Profile`，针对模型能力与任务特征输出 `stage_model_map` 与 `param_overrides`（附人类可读 `reason` 全量落账）。
- **克制演进纪律**：
  - CP0–CP1 采用 `passthrough` 模式（透传固定模型与默认参数，不提前造玄学规则）；
  - CP2 拿到首批四基线实测画像后，先写 **2–5 条可证伪的确定性硬规则**（例：若某模型 `multi_file_planning < 0.7`，自动将 `plan` 切给强模型或将 `task_granularity` 收细为 `fine`）；
  - 积累 100+ 真实 `Experiment Record` 后，再演进为预算约束下的帕累托自动推荐器。

---

### 3.2 子系统 2：`knowledge/`（OKS 独立依赖适配层）

#### `M2.1 oks_bridge`（双库隔离挂载与受控召回）
- **职责**：通过 Python 包/CLI 无侵入调用独立的 `open-knowledge-studio`，严禁修改 OKS 源码。
- **核心机制**：
  - 物理分离 `kb_public/` 与 `kb_private/`（`allow_private` 默认 `false`，私密库永不外发云端 API）；
  - 运行前锁定快照指纹，支持 `git:<40-hex>` 或本地无 Git 时的 `dir_sha256:<64-hex>`；
  - 软件工程任务默认**优先召回 `wiki/anti-pattern`（踩坑反模式）与项目规范**，按 `oks_recall_top_k` 与字符上限硬截断，并记录 `oks recall --explain` 打分详情至 `oks_recall.json`。

#### `M2.2 experience_sink`（防垃圾化的外环经验沉淀）
- **职责**：从 `dev` 集失败轨迹提炼共性教训写入 `$AR_OKS_DIR/drafts/`，**绝不绕过人工审核直接写进正式 `wiki/`**。
- **两道防线**：
  1. **确定性反过拟合检查**：直接拦截包含具体题号、绝对路径、单题专属变量名的条目；
  2. **人工审核门禁**：优先聚合跨 ≥2 道失败题的共性模式生成 `oks_candidate.json` 与 Markdown 草案，由开发者审核确认后方晋升为 `wiki/anti-pattern/`。

---

### 3.3 子系统 3：`harness/`（无头受控执行引擎）

#### 底层执行基元：`tools.py`（4 个纯 Python 原子工具自建极简循环）
坚决**不封装黑盒 CLI（如 Claude Code / Codex）**作为主执行环（防止绑死厂商后端无法接 Colab vLLM、防止内部黑盒压缩与重试破坏路径锁/硬重置/精确 `EventStream` 归因）。参考 `mini-SWE-agent` 范式，用 200–400 行纯 Python + OpenAI-compatible / Gemini SDK 构建极简工具循环，只暴露 **4 个确定性原子工具**：

| 工具签名 | 权限等级 | 核心约束 |
| :--- | :--- | :--- |
| `read_file(path, start_line, end_line)` | L1 只读 | 带行号输出，强制限制单次行数上限，禁止越出工作区根目录（防 `../` 路径穿越） |
| `search_code(pattern, glob)` | L1 只读 | 基于 `rg` / AST / Python 正则检索，强制限制匹配条数与输出字节截断 |
| `apply_edit(path, old_str, new_str)` | L2 受限写 | **唯一匹配替换**（非唯一直接报错）；**当目标文件不存在且 `old_str == ""` 时允许安全新建文件**（如新增单测）；写入前由服务端硬校验 `path` 必须在 `Owned-Paths` 白名单内，越界直接拒绝 |
| `run_shell(cmd, timeout_s)` | L2 受限写 | 仅在工作区根目录执行，强制硬超时、固定头尾输出截断、屏蔽宿主机敏感环境变量与 `.git/` 破坏命令；即使命令在工作区内偷改了白名单外文件，也会在门禁阶段被全量 `git status/diff` 拦截 |

> **代码级只读隔离收益**：`PLAN` 阶段仅注册前 2 个工具（`read_file`, `search_code`），`BUILD` 阶段再挂载后 2 个（`apply_edit`, `run_shell`），零额外框架包袱。

#### `M3.1 stage_runner`（有界 4 态状态机）
统一通过 OpenAI-compatible / Gemini API 对接云端模型或 Colab vLLM，每步事件只追加写入 `trace.jsonl`：
1. **`PLAN`（L1 只读）**：仅注册 `read_file / search_code / M2.1 oks_bridge`；禁止改文件；强制输出结构化 `plan.json`（定位文件、修改步骤、自测命令、以及向 `M3.2` 申请的候选 `owned_paths` 与子任务清单）。
2. **`BUILD`（L2 受限写）**：由 `M3.2` 审批冻结 `Owned-Paths` 后派发执行，工具层硬拦截白名单外写入。
3. **`VERIFY_REPAIR`（有界修复 + 达阈硬重置）**：跑公开/自写测试；连续未降错次数达到 `reset_after_failed_repairs`（默认 2 次）时，**代码级强制执行 `git reset --hard` 并清空污染上下文**，只携精简失败摘要重新规划或止损。
4. **前置硬门禁（`VERIFY_REPAIR → REVIEW` 之间强制触发 `M3.3 stop_gates`）**：全量扫描 staged + unstaged + untracked 变更；任意门禁不通过即返回非零码硬打回 `BUILD/VERIFY_REPAIR`，绝不浪费强模型额度进入盲审。
5. **`REVIEW`（L1 独立盲审 + 纯净导出）**：物理清空对话上下文，只喂任务描述 + `git diff` + 测试输出做独立复查 → 终检一次 `stop_gates` 幂等复核 → 冻结导出纯净 `solution.patch`、`trace.jsonl` 与 `lineage_receipt.json`。

#### `M3.2 team_dispatcher`（组织决策与服务端路径锁）
- **4 字段硬契约（缺一不可）**：`Role`（`locator | implementer | test_writer | reviewer`）、`Owned-Paths`（依据 `plan.json` 审批锁定并写入白名单；并行子任务路径交集非空直接拒派）、`Mounted-Skills`（确定性路由，上限 `<= 2` 个）、`Acceptance`（子任务结束局部验收命令）。
- **防过度拆分**：单文件小任务单 Agent 走完，复杂跨模块任务才拆分；CP0–CP1 采用串行独立干净上下文派发，P2 演进至多 Git Worktree 并发。

#### `M3.3 stop_gates`（3 条代码级硬门禁）
在 **`VERIFY_REPAIR → REVIEW` 切换前**（及最终导出补丁前）扫描全量变更（staged + unstaged + untracked），触发即返回非零退出码硬拦截（绝不靠口头提醒）：
1. **禁止削弱测试门禁**：AST/正则扫描测试目录 diff，发现删除断言、`@Disabled`/`pytest.mark.skip`、放宽容差或注释测试，直接 `BLOCK`；
2. **越权路径门禁**：改动或新增了 `Owned-Paths` 白名单之外的任何文件（含通过 `run_shell` 侧写产生的文件），直接 `BLOCK`；
3. **大段未验改动门禁**：净变更超过 `max_unverified_diff_lines`（默认 150 行）且期间无有效测试运行记录，直接 `BLOCK`。

---

### 3.4 子系统 4：`evals/`（独立评测与外环裁决）

#### `M4.1 pack_loader`（四层切分与防泄漏管理）
兼容 `open-agent-evals` 的 `catalog.yaml` 与校验脚本，严格按**仓库/项目族分组切分（Group Split）**，防止同仓代码风格泄漏：
- **`smoke/`**：冒烟验证链路，不计入性能宣称；
- **`dev/`**：允许读取全量 `trace.jsonl`，用于失败分析与提炼候选配方/OKS 草案；
- **`validation/`**：隐藏测试位于 `$AR_EVAL_SECRETS_DIR/validation/`，仅向 `M4.3` 暴露指标与配对胜负，驱动 `keep / rollback`；
- **`sealed_holdout/`**：隐藏测试位于 `$AR_EVAL_SECRETS_DIR/sealed_holdout/`，调优期开发者与 AI **严禁查看断言**，仅用于 `reusable` 终审。

#### `M4.2 sandbox_judge`（物理隔离裁判与批跑入口）
- **反作弊执行流**：`harness/` 在物理不含隐藏测试的工作区 A 产出 `solution.patch` → `sandbox_judge` 创建全新干净工作区 B（同一基础 Commit）→ `git apply solution.patch` → 从 `$AR_EVAL_SECRETS_DIR/<split>/` 只读挂载隐藏测试 → 分别跑**目标隐藏测试**与**全量回归测试** → 落盘 `task_trial.json`。
- **统一无头批跑 CLI**：
  ```bash
  python -m autoresearch.evals.batch_run \
    --split validation \
    --recipe recipes/swe/R-SWE-02-DEFECT-REPAIR.json \
    --repeats 3 \
    --isolation subprocess_worktree \
    --output /drive/ar_runs/batch_001
  ```

#### `M4.3 feedback_gate`（四维帕累托裁决与画像更新）
消费多条 `task_trial.json`，读取开跑前锁死的 `eval_packs/governance.yaml`（记录其 `governance_policy_sha256`）生成 `batch_verdict.json`：
1. **交付效果与稳定性**：`pass@1`、连续 k 次全通过率 `pass^k`、子测试通过率；
2. **零回归率**：既有回归测试 100% 不破坏的比例（**一票否决硬指标**）；
3. **工程经济性**：平均返工轮次、总 Token、单题耗时与美元费用；
4. **系统复杂度**：角色数、挂载 Skill 数、路由规则数、人工介入次数（支持证据驱动的减法优化）。
- 同时输出逐题配对明细（`Win` 旧错新对 / `Regression` 旧对新错 / `Tie`），并单独统计 `infra_error` 占比（基础设施异常超阈值整批作废重跑，不污染配方结论）。
- 仅当**无严重回归且实现四维帕累托支配**时判 `keep` 并回写更新 `eval_packs/models/<model>.yaml`；样本未达统计功效时诚实标 `inconclusive`；否则判 `rollback` 并引导沉淀负向证据。

---

## 四、v0.4 精简无 Bug 契约体系与运行工件协议（直接开工标准）

彻底修复此前蓝图的全部 7 处工程冲突（拆开单题/批裁决、拆开源配方/冻结配方并补齐 `stage_model_map`、结构化三元组替代自由字符串表达式、拆开内环召回/外环提案、支持 `isolation_mode` 解绑 Colab 与 Docker、解除同仓 SHA 自引用、统一隐藏测试路径）。

### 4.1 8 份契约的分层校验规则（阶段 1 必填核心，阶段 2+ 渐进开启）
| 契约文件（`contracts/`） | CP0 / 阶段 1 强制必填（不填即报错） | 阶段 2+ 逐步启用（阶段 1 允许 `optional / null`） |
| :--- | :--- | :--- |
| **`recipe.schema.json`** | `schema_version`, `recipe_id`, `version`, `domain`, `stages`, `guardrails (max_budget_usd, max_total_steps, max_unverified_diff_lines)`, `tunable_params (3个核心参数)`, `stage_skills`, `feedback_branches`（结构化三元组） | `positive_evidence`, `negative_evidence (含 re_evaluation_trigger)`, `method_references`, `applicability_predicates`, `revision_history` |
| **`resolved-recipe.schema.json`** | `schema_version`, `recipe_id`, `recipe_version`, `recipe_content_sha256`, `router_mode`, `stage_model_map`, `resolved_params`, `guardrails` | `router_rule_ids`, `capability_profile_refs` |
| **`dispatch-contract.schema.json`** | `dispatch_id`, `run_id`, `stage`, `role`, `owned_paths`, `mounted_skills (<=2)`, `acceptance_cmd`, `stop_gate_results` | `skills_catalog_sha256`, `worktree_path` |
| **`oks-recall.schema.json`** | `run_id`, `stage`, `oks_snapshot_ref (git:<sha> \| dir_sha256:<hash>)`, `allow_private`, `recalled_items` | `explain_score_breakdown`, `kb_private_snapshot_ref` |
| **`oks-candidate.schema.json`** | `candidate_id`, `draft_path`, `failure_pattern`, `evidence_run_ids`, `proposed_anti_pattern`, `overfit_check_passed` | `applicability_scope`, `reviewer_signoff` |
| **`task-trial.schema.json`** | `trial_id`, `run_id`, `task_id`, `dataset_split`, `recipe_id`, `recipe_content_sha256`, `status (passed \| failed \| patch_apply_failed \| stop_gate_blocked \| budget_exceeded \| infra_error)`, `isolation_mode`, `patch_applied`, `patch_sha256`, `target_tests_passed`, `regression_tests_passed`, `tokens`, `cost_usd`, `wall_clock_s`, `repair_rounds` | `docker_image_digest (string \| null)`, `target_tests_summary`, 过程探针（`localization_precision/recall`, `verifier_precision` 等） |
| **`batch-verdict.schema.json`** | `batch_id`, `dataset_split`, `baseline_batch_id`, `candidate_batch_id`, `governance_policy_sha256`, `metrics_4d (delivery/safety/economics/complexity)`, `paired_outcomes (wins/regressions/ties)`, `verdict (keep \| rollback \| inconclusive)` | `p_value`, `bootstrap_ci_95`, `infra_error_rate` |
| **`lineage-receipt.schema.json`** | `run_id`, `idempotency_key`, `repo_commit_sha`, `recipe_content_sha256`, `oks_snapshot_ref`, `model_snapshot_id`, `isolation_mode`, `docker_image_digest (nullable)` | `parent_run_id`, `reconcile_status` |

### 4.2 单次运行工件目录协议（`runs/<run_id>/`）与 Day 3 联调 CLI 握手
为确保开发 A 与开发 B 零接口扯皮，单次运行的所有文件按以下固定路径单向交接：

```text
runs/<run_id>/
├── task_input.json             # [B 写: M4.1] 题目描述、基础仓库 Commit、公开测试命令（严禁含隐藏测试）
├── resolved_recipe.json        # [B 写: M1.2+M1.3] 运行前冻结的配方与 stage_model_map
├── oks_recall.json             # [B 写: M2.1] 召回的反模式与快照指纹（CP0 可为空列表占位）
├── plan.json                   # [A 写: M3.1 PLAN] 定位结果、步骤与申请的 owned_paths
├── dispatch_contracts.jsonl    # [A 写: M3.2+M3.3] 4 字段派发契约与 Stop Gates 校验结果
├── trace.jsonl                 # [A 写: M3.1] Append-only 全过程事件流
├── solution.patch              # [A 写: M3.1 REVIEW] 过门禁后的纯净 git diff
├── lineage_receipt.json        # [A 写 / B 登记] 不可变运行溯源收据
└── task_trial.json             # [B 写: M4.2] 干净目录 B 打补丁跑外部隐藏测试后的裁判结果
```

**Day 3 联调三步最小 CLI 握手命令**：
```bash
# 1. [B 线] 装填题目并冻结配方 -> 写入 runs/<run_id>/{task_input,resolved_recipe}.json
python -m autoresearch.core.prepare_run --task swe_java_001 --recipe recipes/swe/R-SWE-02-DEFECT-REPAIR.json --out runs/run_001

# 2. [A 线] 无头引擎在隔离目录 A 求解 -> 产出 solution.patch + trace.jsonl + lineage_receipt.json
python -m autoresearch.harness.run_task --run-dir runs/run_001

# 3. [B 线] 隔离裁判在干净目录 B 挂载 $AR_EVAL_SECRETS_DIR 评判 -> 产出 task_trial.json 并过 Schema 校验
python -m autoresearch.evals.judge_trial --run-dir runs/run_001
python scripts/validate_contracts.py --run-dir runs/run_001
```

### 4.3 开工直接可用的标准配置与 JSON 范例

#### ① 源配方范例：`recipes/swe/R-SWE-02-DEFECT-REPAIR.json`（零 `eval()` 结构化条件）
```json
{
  "schema_version": "auto-research.recipe/v0.4",
  "recipe_id": "R-SWE-02-DEFECT-REPAIR",
  "version": "1.0.0",
  "domain": "software-engineering",
  "maturity": { "evidence": "experimental", "adaptation": "conditional" },
  "stages": ["plan", "build", "verify_repair", "review"],
  "guardrails": {
    "max_budget_usd": 0.5,
    "max_total_steps": 24,
    "max_unverified_diff_lines": 150,
    "forbid_test_weakening": true,
    "hide_eval_tests": true
  },
  "tunable_params": {
    "task_granularity": "medium",
    "oks_recall_top_k": 3,
    "reset_after_failed_repairs": 2
  },
  "stage_skills": {
    "plan": ["code-locator", "root-cause-analyzer"],
    "build": ["minimal-patch-editor"],
    "verify_repair": ["targeted-test-runner", "error-reducer"],
    "review": ["blind-diff-reviewer"]
  },
  "feedback_branches": [
    {
      "branch_id": "FB-01-reset-on-stuck-repair",
      "condition": {
        "metric": "consecutive_failed_repairs",
        "operator": "gte",
        "threshold_ref": "tunable_params.reset_after_failed_repairs"
      },
      "action": "hard_reset_workspace_and_replan_with_error_summary"
    },
    {
      "branch_id": "FB-02-scope-creep-escalate",
      "condition": {
        "metric": "owned_paths_violation_count",
        "operator": "gte",
        "threshold_value": 2
      },
      "action": "stop_and_escalate_to_human"
    }
  ]
}
```

#### ② 运行时冻结配方范例：`resolved_recipe.json`
```json
{
  "schema_version": "auto-research.resolved-recipe/v0.4",
  "recipe_id": "R-SWE-02-DEFECT-REPAIR",
  "recipe_version": "1.0.0",
  "recipe_content_sha256": "<64-hex>",
  "router_mode": "passthrough",
  "stage_model_map": {
    "plan": "gemini-pro-or-vllm-32b",
    "build": "vllm-qwen2.5-coder-32b",
    "verify_repair": "vllm-qwen2.5-coder-32b",
    "review": "gemini-pro-or-vllm-32b"
  },
  "resolved_params": {
    "task_granularity": "medium",
    "oks_recall_top_k": 3,
    "reset_after_failed_repairs": 2
  },
  "guardrails": {
    "max_budget_usd": 0.5,
    "max_total_steps": 24,
    "max_unverified_diff_lines": 150
  }
}
```

#### ③ 单题试跑记录范例：`task_trial.json`
```json
{
  "schema_version": "auto-research.task-trial/v0.4",
  "trial_id": "tr_20261124_001",
  "run_id": "run_20261124_001",
  "task_id": "swe_py_001",
  "dataset_split": "validation",
  "recipe_id": "R-SWE-02-DEFECT-REPAIR",
  "recipe_content_sha256": "<64-hex>",
  "status": "passed",
  "isolation_mode": "subprocess_worktree",
  "docker_image_digest": null,
  "patch_applied": true,
  "patch_sha256": "<64-hex>",
  "target_tests_passed": true,
  "regression_tests_passed": true,
  "tokens": { "prompt": 18420, "completion": 2310 },
  "cost_usd": 0.032,
  "wall_clock_s": 42.6,
  "repair_rounds": 1
}
```

#### ④ 整批裁决记录范例：`batch_verdict.json`
```json
{
  "schema_version": "auto-research.batch-verdict/v0.4",
  "batch_id": "bv_20261215_v2_vs_v1",
  "dataset_split": "validation",
  "baseline_batch_id": "batch_v1_001",
  "candidate_batch_id": "batch_v2_001",
  "governance_policy_sha256": "<64-hex>",
  "metrics_4d": {
    "delivery": {
      "pass_at_1": { "baseline": 0.53, "candidate": 0.67 },
      "pass_pow_3": { "baseline": 0.40, "candidate": 0.53 }
    },
    "safety": {
      "zero_regression_rate": { "baseline": 0.93, "candidate": 1.00 }
    },
    "economics": {
      "avg_repair_rounds": { "baseline": 1.8, "candidate": 1.2 },
      "avg_tokens": { "baseline": 24500, "candidate": 21200 },
      "avg_wall_clock_s": { "baseline": 64.2, "candidate": 51.0 },
      "avg_cost_usd": { "baseline": 0.041, "candidate": 0.035 }
    },
    "complexity": {
      "roles_count": 2,
      "max_skills_per_stage": 2,
      "router_rules_count": 3,
      "human_interventions": 0
    }
  },
  "paired_outcomes": { "wins": ["swe_py_003", "swe_py_011"], "regressions": [], "ties": 13 },
  "verdict": "inconclusive",
  "verdict_reason": "Pilot 样本量 n=15 正向趋势清晰且零回归，按统计纪律标为 inconclusive，待扩题或留档进入下一轮验证。"
}
```

#### ⑤ 外置治理门槛与任务索引范例：`eval_packs/governance.yaml` & `catalog.yaml`
```yaml
# eval_packs/governance.yaml（开跑前锁定，M4.3 只读加载并记入 governance_policy_sha256）
schema_version: "auto-research.governance/v0.4"
zero_regression_min: 1.00            # 既有测试零回归一票否决线
max_infra_error_rate: 0.05           # 基础设施报错超过 5% 整批作废重跑
min_repeats_per_task: 3              # 每题最小重复次数（计算 pass^3）
min_independent_tasks_for_keep: 15   # 低于此独立题量强制标 inconclusive
pareto_min_pass_at_1_gain: 0.05      # 效果维最小正向改进幅度
```

```yaml
# eval_packs/catalog.yaml（兼容 open-agent-evals，按仓库 group_id 分组防泄漏）
tasks:
  - task_id: swe_java_001
    domain: software-engineering
    language: java17
    split: smoke
    group_id: repo_java_anchor
    repo_url: "https://github.com/example/java-anchor.git"
    base_commit: "<40-hex>"
    public_test_cmd: "mvn test -Dtest=PublicSmokeTest"
    secret_test_relpath: "smoke/swe_java_001/hidden_tests.patch"
```

---

## 五、算力利用与安全隔离方案（不碰本机显卡，解除 Colab/Docker 冲突）

### 5.1 算力资源最优配置（全程不消耗个人笔记本显卡）
| 资源 | 规格 | 在项目中的明确分工 |
| :--- | :--- | :--- |
| **个人笔记本** | 本地 CPU 轻量开发 | 只写代码、跑单元测试、单题冒烟联调，**绝不跑本地大模型、不烧个人显卡** |
| **Google AI Ultra 20x<br>Colab 云端 GPU** | 2,000 CU/月；A100/H100 (80GB)、L4 (24GB)；支持 **24h 后台运行** | **批量评测与消融主力**：在 A100 (80GB) 上部署固定版本 32B 开源编码模型（vLLM + `temp=0`），夜间挂 24h 后台跑多轮对照实验，零现金 API 费且模型版本锁死不漂移 |
| **Google AI Ultra 20x<br>强模型配额** | 20 倍高配额云端强模型 | 负责高智力规划（`PLAN`）、盲审（`REVIEW`）、分析 `dev` 失败日志提炼 `drafts/` 与 `Recipe v2` |
| **Google One 30 TB** | 云盘直连 Colab | 归档 Colab 批跑产生的全量 `trace.jsonl`、patch、trial 记录与 `reproduction.zip`，不占本地 C 盘与 Git 仓 |
| **实验室服务器（P3 按需）** | 校内私有算力 | 未来接入严禁出网的实验室私密科研数据时启用（优先“本地脱敏传结构 + 真实数据本地跑脚本”） |

### 5.2 彻底解决 Colab 与 Docker 冲突的双隔离模式
Google Colab 本身运行在受限容器内，原生无法启动特权 Docker Daemon。因此 v0.4 按任务安全级别明确两种合法隔离模式：
1. **`subprocess_worktree`（CP0–CP2 可信开源基准 & 纯 Colab 24h 批跑主力模式）**：
   - 在 Colab 本机内直连 `localhost:8000` vLLM（零跨网断连与隧道风控），采用**物理隔离双临时目录**：工作目录 A（`mkdtemp` + Git Worktree，不含任何隐藏测试）跑完 `harness/` 后仅导出 `solution.patch` 并销毁；裁判进程另起干净目录 B 打补丁并挂载隐藏测试运行，结果直写 30 TB Google Drive；`docker_image_digest` 记为 `null`。
2. **`rootless_docker`（不可信外部仓库 / 本地 `sealed_holdout` / 实验室 `kb_private/` 强隔离模式）**：
   - **算力与数据物理分离**：Colab A100 降级为**纯无状态 OpenAI-compatible vLLM 推理端点**；实验室/本地 Linux 宿主机运行无头引擎与 **rootless Docker 强隔离裁判**（只读挂载基线、禁用公网外发、严禁挂载 Docker Socket、严禁注入宿主机密钥与 Git Token、强配资源限额），隐藏测试集与 `kb_private/` 全程留在本地磁盘绝不上云。
   - **隧道安全红线**：连接 Colab vLLM 必须使用 **Tailscale 私网或 SSH 反向隧道 + vLLM `--api-key` Bearer 鉴权**，严禁裸奔暴露无鉴权公网端口，且批跑脚本必须支持断连后按 `run_id` 续跑。

### 5.3 L1 / L2 / L3 操作权限分级（外部仓库一律视为不可信输入）
- **L1（只读）**：读代码、搜索、查 OKS、静态检查 → 阶段内全自动放行；
- **L2（受限写）**：在隔离工作区内按 `Owned-Paths` 改代码、跑单测 → 沙箱/路径锁内自动执行；
- **L3（高危）**：`git push` 主干、合 PR、删数据、部署、超预算调用、`drafts → wiki` 知识晋升、`reusable` 发布 → **强制人工拍板**，执行引擎物理不持有对应写凭证。

---

## 六、科学评测纪律与务实外层 RSI 闭环

### 6.1 三阶段统计演进（杜绝小样本吹牛）
- **Phase 1（Pilot 可行性验证，10–15 题）**：每题重复 3–5 次，验证全链路、排查作弊、校准指标。小样本下即使正向占优，未达统计功效时结论**必须诚实标注为 `inconclusive`**。
- **Phase 2（四基线配对对照，15–30 题）**：锁死同一固定权重模型与 `temp=0`，在同一批跨仓题目上跑 4 组硬对照：
  1. **Baseline 0**：裸单 Agent（4 工具直出，无配方无门禁）；
  2. **Baseline 1**：静态固定流（固定 4 阶段，无 OKS 无硬重置无路径锁）；
  3. **Baseline 2**：组织护栏流（加 4 字段契约 + Stop Gates + 失败硬重置）；
  4. **Full Recipe**：完整 `Recipe v1`（加 OKS 反模式召回 + 实测能力路由）。
- **Phase 3（统计功效晋升，50+ 独立任务）**：引入配对 McNemar 检验 / Bootstrap 95% 置信区间作为 `reusable` 晋升门槛。

### 6.2 首次外层 RSI 严格单轮验真流程（严守 Level A）
1. **锁死控制变量**：锁定 Harness 代码版本、模型权重快照、`temp=0` 与 `M1.3` 路由规则；
2. **仅从 `dev` 学习**：分析 `dev` 失败轨迹 → `M2.2` 过反过拟合检查生成 `drafts/` → **人工审核**晋升 1–3 条硬教训进 `wiki/anti-pattern/` → 形成聚焦改动的 `Recipe v2`；
3. **`validation` 客观裁决**：挂 Colab A100 跑 `v2` vs `v1` 配对对照 → `M4.3` 输出四维帕累托裁决 `batch_verdict.json`；
4. **终审或负向归档**：
   - 若 `keep`：挂载外部 `$AR_EVAL_SECRETS_DIR/sealed_holdout/` 做独立盲审验真；
   - 若 `rollback`：完整保留失败记录，写入 Recipe 的结构化**负向证据 + 重评触发器**（科研诚实本身即高价值资产）。

---

## 七、2 人核心分工、开工决议与 CP0–CP3 路线图（适配课余每周 30–40h）

### 7.1 两人核心任务定义（高度互补，以 `contracts/` + `runs/<run_id>/` 硬契约握手）

#### 主线 A：组织 Agent 抽取成熟 Harness 的模块机制与工程经验（执行底座线）
- **核心使命**：解决 **“执行引擎怎么像顶级工程 Agent 一样稳、控得住、看得清”**。通过组织 Coding Agent 深度拆解成熟开源/既有 Harness（`mini-SWE-agent`、`SWE-agent`、`OpenHands`、`MastraWork`、`AAW` 等）的实战源码与踩坑经验，提炼经过验证的底层控制机制，固化为本仓极简可控的纯 Python 无头 `harness/` 引擎（`tools.py` + `M3.1–M3.3` + `scripts/check_imports.py` + `scripts/colab_batch_run.py`）。
- **防偏航铁律（问题驱动抽取，拒绝泛泛写调研或照搬重框架）**：只围绕下面 **6 个具体工程机制**做靶向抽取，且每抽一条必须直接落成带单元测试的精简代码：
  1. **原子工具与编辑容错**（参考 `mini-SWE-agent` / `Aider`）：行号读取、唯一匹配替换、`old_str == ""` 安全建文件与明确报错提示；
  2. **上下文防腐烂机制**：超长终端输出头尾截断、连续失败达阈值触发 `git reset --hard` 并清空污染上下文；
  3. **L1/L2 权限隔离与服务端路径锁**（抽自 `MastraWork` + `AAW`）：阶段级工具注册隔离、`Owned-Paths` 写入白名单硬拦截；
  4. **确定性代码门禁 `stop_gates`**（抽自 `AAW`）：禁削弱测试、禁越权改动（含 `run_shell` 侧写扫查）、禁大段未验 diff；
  5. **可观测事件流与断点恢复**（参考 `OpenHands` / `agentarts`）：只追加 `trace.jsonl` 与结构化步数/Token 统计；
  6. **无头批跑与安全沙箱**：Colab A100 `localhost` vLLM + 双目录 `subprocess_worktree` 及按需 `rootless_docker` 远程调 vLLM。

#### 主线 B：软件工程全生命周期的抽象具体化与参数化（配方与评测线）
- **核心使命**：解决 **“软件工程全生命周期怎么变成可版本化、可量化调参、可客观验证的配方与知识资产”**。将软件工程全生命周期拆解为标准阶段、明确输入/输出工件、结构化可调参数、原子 `skills/`、OKS 反模式与客观评测标尺（落位 `contracts/` + `recipes/` + `skills/` + `core/` + `knowledge/` + `evals/`）。
- **防偏航铁律（全景建图、切片落地、参数渐进暴露）**：先建全生命周期 6 阶段抽象图谱，但代码与评测按 P0 → P1 → P2 逐段激活；**每新增 1 个对外暴露的可调参数，必须能在 `evals/` 上用配对对照实验检验其对效果/回归/成本的真实影响**，绝不闭门堆砌玄学参数：

| 生命周期阶段 | 激活时机 | 标准化输入 → 输出工件 | 核心可量化参数与控制旋钮 |
| :--- | :--- | :--- | :--- |
| **S1 `FRAME` 需求澄清与边界定义** | **P1 激活** | 原始自然语言需求 → `spec.json` + 验收断言草案 | 最大澄清轮次、歧义停止阈值 |
| **S2 `PLAN` 代码定位与方案规划** | **P0 激活** | `task_input.json` + OKS 召回 → `plan.json`（含候选 `owned_paths`） | **`oks_recall_top_k`**（首批开放）、只读定位步数上限 |
| **S3 `DISPATCH` 任务拆分与契约派发** | **P0 串行 / P2 并行** | `plan.json` → 4 字段 `dispatch_contracts.jsonl` | **`task_granularity`**（`coarse \| medium \| fine`，首批开放）、单阶段 `mounted_skills <= 2` |
| **S4 `BUILD` 受控编码实现** | **P0 激活** | `dispatch_contract` → 隔离工作区改动 | `max_unverified_diff_lines`（默认 150）、单阶段步数与预算上限 |
| **S5 `VERIFY_REPAIR` 验证与有界修复** | **P0 激活** | 公开/自写测试命令 → 过门禁代码或硬重置重规划 | **`reset_after_failed_repairs`**（默认 2，首批开放）、结构化 `feedback_branches` |
| **S6 `REVIEW & LEARN` 盲审、裁决与反哺** | **P0 激活** | `solution.patch` + `$AR_EVAL_SECRETS_DIR` → `task_trial.json` / `batch_verdict.json` / OKS `drafts/` | 外置 `eval_packs/governance.yaml` 裁决门槛、反过拟合沉淀规则 |

- **两条主线的精准咬合点**：主线 B 把软件工程生命周期参数化并写进 `resolved_recipe.json` 与评测标尺；主线 A 从成熟 Harness 抽出的底层机制把这些参数变成**代码级硬控制力**，双方在 `runs/<run_id>/` 上零耦合握手。

### 7.2 CP0 开工五大硬决策拍板纪要（2026-11-24 启动）
1. **底层执行环**：坚决自建 **4 个纯 Python 原子工具极简循环**（`read_file / search_code / apply_edit / run_shell`），不封装黑盒 CLI；
2. **Colab 与隔离**：纯开源 24h 批跑优先走 Colab 本机 vLLM + 双临时目录 `subprocess_worktree`；涉及不可信仓库 / 本地 `sealed_holdout` / 私密库时，走 **Colab 无状态 vLLM（私网隧道+鉴权）+ 实验室/本地机 rootless Docker 强隔离**；
3. **OKS 处置**：保持 `open-knowledge-studio` 为独立 Python 依赖包、**绝不归档原仓**，在 `pyproject.toml` 锁死 Git Tag/Commit；
4. **首批扩充语言**：**CP2 新增 10–15 题 100% 全选 Python**（按独立开源仓 Group Split 防泄漏），保留现有 **1 个 Java 17 / Maven 任务**作为跨语言兼容性锚点；
5. **CP0 首轮 3 天冲刺握手（2026-11-24 → 11-27 周五晚）**：严守 **`v0.4` 8 份精简契约**（绝不回退 `v0.3` 混表 `eval-record.json`），将 Day 3 聚焦在最小可跑闭环，避免外围模块拖死主干握手。

| 事项 | 负责人 | 2026-11-27（Day 3 周五晚）**硬握手红线（必达）** | 顺延至 CP1（不阻塞 Day 3 握手） |
| :--- | :--- | :--- | :--- |
| **主线 A**<br>（Harness 机制抽取与执行底座） | **李昱鹏** | 初始化 `auto-research/` 单仓 + `scripts/check_imports.py`；针对工具容错/截断/路径锁完成首批成熟 Harness 机制抽取并落地 4 原子工具极简循环（直连云端 API）；跑通 `M3.1` 4 态流转 + `Owned-Paths` 路径锁最小拦截；按 `runs/<run_id>/` 协议产出真实 `solution.patch` + `trace.jsonl` + `lineage_receipt.json` | 深度补齐 `stop_gates` 3 条完整 AST/正则门禁与硬重置机制；打通 Colab A100 vLLM 24h 批跑与私网隧道 |
| **主线 B**<br>（软工全生命周期具体化与参数化） | **陈向东** | 落定 **`v0.4` 8 份精简 Schema** + `validate_contracts.py`；完成 P0 切片（`S2–S6`）首版 `R-SWE-02-DEFECT-REPAIR.json` 参数化与 `M1.2 recipe_engine` 冻结 `resolved_recipe.json`；落定 `eval_packs/catalog.yaml` + `governance.yaml`，跑通 Java 17（或 1 道轻 Python 冒烟题）的 `M4.1` + `M4.2` 双目录隔离裁判，输出过校验的 **`task_trial.json`** | 从 `agentarts` 迁入完整 SQLite 原子账本与 `reconcile`（Day 3 先用最小 JSONL/轻表记账）；正式挂载 OKS 双库 3 核心函数与首批 `skills/` 文档细化 |
| **首次交叉复验** | **双方共同** | **Contract Handshake（11/27 晚）**：跑通 4.2 节三步 CLI 握手（`prepare_run → run_task → judge_trial → validate_contracts`），互审 `check_imports.py` 依赖防火墙与外挂目录隔离 | — |

### 7.3 四个硬验收检查点（CP0–CP3）
| 检查点 | 预估周期 | 主线 A（Harness 机制抽取与执行） | 主线 B（软工生命周期参数化与评测） | 硬过关验收线（做到才算过） |
| :--- | :--- | :--- | :--- | :--- |
| **CP0**<br>跑通第 1 道真题 | **3–7 天**<br>（Day 3 首次握手） | 建新仓 + `check_imports.py` + 抽取落地 4 原子工具与极简 4 态无头执行环（直连云端 API）+ 最小路径锁 | 落定 8 份 v0.4 轻量化契约 + `governance.yaml` + P0 首版参数化配方 + 迁入 Java 17（或轻 Python 冒烟题）+ 外部隔离裁判 | 三步 CLI 从任务描述跑出真实 `solution.patch`，外部隔离裁判给出第一份过校验、真实 `PASS / FAIL` 的 `task_trial.json` |
| **CP1**<br>护栏、账本、OKS 与 Colab 通道 | **1–2 周** | 抽齐并落地 `M3.2` 路径锁、`M3.3` 三条完整 Stop Gates、上下文截断与连续失败 2 次硬重置；打通 Colab A100 vLLM 24h 后台批跑 + Drive 归档 | 迁入 SQLite 原子账本与 `reconcile`；以独立依赖接通 OKS（双库隔离 + 快照锁定 + 反模式优先召回）；完善 `S2–S6` 原子 `skills/` 规范 | 故意构造“删测试/改越权文件”负例，门禁 100% 非零码拦截；Colab 后台无人值守跑通多轮重复实验 |
| **CP2**<br>10–15 题与参数化价值对照 | **约 2 周** | 挂 Colab A100 后台跑完四组强基线对照（每题 3–5 次，锁固定模型 + `temp=0`）；配合按需接入 rootless Docker | 按 Group Split 扩充 **10–15 道 100% Python** 真实软件维护题（保留 Java 17 锚点）；落地 `M4.3` 四维帕累托对比，验证首批 3 个核心参数的实际敏感度 | 产出首份可独立复验的 Pilot 对照报告（诚实标注 `inconclusive`）；基于真实画像激活 2–3 条 `M1.3` 透明路由规则 |
| **CP3**<br>首次 Level A 单轮 RSI 验真 | **1–2 周** | 锁死执行代码与模型，承接 `Recipe v2` 在 `validation` 与 `sealed_holdout` 的批跑复现 | 基于 `dev` 失败日志用 `M2.2` 过滤沉淀 `drafts/` → 人工审核晋升 → 调优参数/反模式生成 `Recipe v2` → 输出最终 `batch_verdict.json` 与复现包 | 拿到经得起同行与太原理工大学实验室老师独立复验的实证结果（无论 `keep` 还是诚实 `rollback` 负向证据），随后向 P1（`S1 FRAME` 需求参数化）与 P3（实验室科研）演进 |

### 7.4 极简团队协作纪律
1. **每周固定 1 次 30 分钟复盘**：只看本周真实失败轨迹与 `batch_verdict.json`，共同拍板下一轮只改哪一处；
2. **合并前交叉干净目录复验**：重大里程碑必须由另一人在全新干净环境跑通 `reproduction.zip` 才算数；
3. **定期同步实验室指导老师**：CP0 跑通第 1 道真题后即可携真实运行录像与账本复现包向导师汇报，争取路线指导与后续 P3 科研课题对接。

---

## 八、长期演进：如何无缝切入实验室自动化科研（P3）

当软件工程 P0–P1 闭环经 CP3 验证稳固后，**底层四大子系统代码与账本/评测纪律完全不动**，只需插拔三类外部资产即可平滑切入太原理工大学实验室的材料、医疗等自动化科研场景：
1. **换领域 Recipe**：新增 `recipes/materials/`、`recipes/biomed/`（阶段替换为 `DATA_AUDIT → FEATURE_ENG → MODEL_FIT → SENSITIVITY_CHECK → REPORT`）；
2. **换工具插件与私密知识**：在 `tools.py` 挂载科研数据分析/仿真脚本工具，在 `$AR_OKS_DIR/kb_private/` 挂载实验室未发表经验与约束（原始私密数据留在本地/实验室，复现导出走白名单脱敏）；
3. **换学科评测包**：在 `eval_packs/` 与 `$AR_EVAL_SECRETS_DIR` 挂载带留出验证集、物理/领域硬约束检查与统计复验脚本的科研评测包，沉淀实验室正式背书与高水平成果。
