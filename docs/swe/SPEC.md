# Auto Research — 软件工程引擎技术规格说明书（SPEC）

> **版本**：v0.4.2（已收紧隔离分级、哈希口径、预算恢复与批裁决分支）  
> **对应契约**：`contracts/*.schema.json`（v0.4 冻结版）  
> **实现状态声明**：本文档为**目标技术规格**，不可据此推定全部模块已实现。截至 Sprint 1 收尾，代码库已实装：`contracts/`、`_contracts.py`、`scripts/check_imports.py`、`scripts/validate_contracts.py`、`.github/workflows/swe-ci.yml`、`core/recipe_engine.py`、`harness/run_task.py`、`stage_runner.py`、`providers.py`、`tools.py`、`team_dispatcher.py`、`evals/pack_loader.py`、`evals/sandbox_judge.py`；以下模块仍为待按 [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md) 在 Sprint 2–4 落地的占位骨架：`core/project_store.py`、`core/capability_router.py`、`harness/stop_gates.py`、`evals/feedback_gate.py`、`knowledge/oks_bridge.py`、`knowledge/experience_sink.py`。  
> **配套文档**：产品需求见 [PRD.md](PRD.md)，任务与测试矩阵见 [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md)

---

## 1. 总体架构与单向依赖防火墙

软件工程无头引擎位于 `src/autoresearch/`，划分为 4 大子系统、11 个核心模块，与原研究平台共用仓库但保持代码与测试边界隔离。

![Auto Research 四大子系统架构与单向依赖防火墙](assets/system-architecture.svg)

> **可编辑源文件**：[assets/system-architecture.svg](assets/system-architecture.svg)（支持直接拖入 Figma、Inkscape、Draw.io 或 PowerPoint → 右键“转换为形状”编辑）

### 单向依赖防火墙（由 [check_imports.py](../../scripts/check_imports.py) 强制执行）
- `harness/` **严禁**导入 `evals/`（杜绝执行侧访问裁判逻辑或隐藏测试加载器）。
- 跨子系统交接一律通过 `contracts/` 冻结 Schema 与 `runs/<run_id>/` 工件目录完成。
- 软工引擎模块不得反向依赖前端代码或原平台非共享模块。

---

## 2. 冻结契约与标准运行目录协议

### 2.1 8 份 v0.4 公共契约（`contracts/`）

| 契约文件 | `schema_version` | 生产方 | 消费方 |
| :--- | :--- | :--- | :--- |
| `recipe.schema.json` | `auto-research.recipe/v0.4` | 配方作者 / 审核晋升 | `recipe_engine` |
| `resolved-recipe.schema.json` | `auto-research.resolved-recipe/v0.4` | `recipe_engine` | `run_task` / `sandbox_judge` |
| `dispatch-contract.schema.json` | `auto-research.dispatch-contract/v0.4` | `team_dispatcher` | `stage_runner` / `sandbox_judge` |
| `oks-recall.schema.json` | `auto-research.oks-recall/v0.4` | `oks_bridge` | `stage_runner` / 审计 |
| `oks-candidate.schema.json` | `auto-research.oks-candidate/v0.4` | `experience_sink` | 人工审核 / `drafts/` |
| `lineage-receipt.schema.json` | `auto-research.lineage-receipt/v0.4` | `run_task` | `sandbox_judge` / 复验者 |
| `task-trial.schema.json` | `auto-research.task-trial/v0.4` | `sandbox_judge` | `feedback_gate` / `project_store` |
| `batch-verdict.schema.json` | `auto-research.batch-verdict/v0.4` | `feedback_gate` | 里程碑拍板 / 归档 |

### 2.2 标准工件目录：`runs/<run_id>/`
```text
runs/<run_id>/
├── task_input.json              # prepare_run：run_id, task_id, dataset_split, base_commit, owned_paths, public_test_cmd
├── resolved_recipe.json         # prepare_run：冻结参数、stage_model_map、recipe_content_sha256
├── oks_recall.json              # [CP1+] oks_bridge：召回条目、快照版本、字符数统计
├── plan.json                    # PLAN：只读定位与修复计划
├── dispatch_contracts.jsonl     # team_dispatcher：派发范围与审批状态
├── trace.jsonl                  # EventStream 独占追加：全阶段事件、模型用量、门禁与重置记录
├── solution.patch               # BUILD+VERIFY 通过后导出：git diff 补丁
├── lineage_receipt.json         # run_task 终态产出：项目提交、题目基线、patch_sha256、harness 摘要
├── task_trial.json              # sandbox_judge 独立产出：客观判分记录（唯一真值）
└── source/                      # 临时工作区（归档后可清理，严禁入仓）
```

### 2.3 哈希定义、序列化规范与跨文件一致性不变量

为消除源配方哈希与冻结快照哈希的自指冲突，本规格明确区分两类哈希与两类 Git 提交：

1. **源配方哈希 `recipe_content_sha256`**（现有 v0.4 Schema 必填字段，写入 `resolved_recipe.json`、`lineage_receipt.json`、`task_trial.json`）：
   - **计算对象**：源配方文件 `recipes/.../*.json` 本身。
   - **序列化规则**：`recipe_engine.py` 对源配方 JSON 解析后按 **规范化 JSON（UTF-8、`sort_keys=True`、`separators=(",", ":")`、`ensure_ascii=False`）** 计算 SHA-256（CP0 过渡脚本 `prepare_first_repair.py` 当前按源文件原始 LF 字节计算；在 `recipe_engine.py` 落地切换为规范化口径时，源配方文件需同步规范化并登记切换提交）。
2. **冻结快照哈希 `resolved_recipe_sha256`**（运行受理核对哈希，写入 `trace.jsonl` 起始事件与 `sandbox_judge` 校验日志）：
   - **计算对象**：冻结落盘后的 `runs/<run_id>/resolved_recipe.json` 完整文件字节（落盘必须使用 UTF-8、LF 换行、`indent=2`、`sort_keys=True` 末尾加 `\n`）。
   - **作用**：防止仅核对源配方却在运行前后篡改 `stage_model_map`、`resolved_params` 或 `guardrails`。
3. **两类提交严格区分**：
   - `lineage_receipt.repo_commit_sha`：本项目（`auto-research`）代码仓库的 40 位 Git 提交 SHA；
   - `task_input.base_commit`：待修复目标题目仓库的 40 位基线 Git 提交 SHA。

`sandbox_judge` 受理前必须强制核对以下关联不变量，任一不一致直接拒绝受理（返回非零退出码）：
- `run_id` 在目录名、`task_input.json`、`lineage_receipt.json` 中完全一致；
- `recipe_content_sha256` 在 `resolved_recipe.json` 与 `lineage_receipt.json` 中一致，且与登记源配方匹配；
- `resolved_recipe.json` 实际文件 SHA-256 与 `trace.jsonl` 冻结记录一致；
- `base_commit` 为 40 位 Git SHA 且与 `eval_packs/catalog.yaml` 登记一致；
- 若存在 `solution.patch`，其 SHA-256 必须与 `lineage_receipt.json` / `trace.jsonl` 记录一致。

---

## 3. 核心模块接口规格

### 3.1 `core/recipe_engine.py`（M1.2）
- **职责**：加载源配方 `recipes/.../*.json`，校验 `recipe.schema.json`，结合 `capability_router` 与任务元数据生成确定性的 `resolved_recipe.json`。
- **不变量**：
  - 同输入产生字节级一致的 `resolved_recipe.json` 与 `recipe_content_sha256`；
  - 拒绝任何包含 `promotion_thresholds` 字段的源配方；
  - 目标 `runs/<run_id>/` 已存在时拒绝覆盖。

### 3.2 `core/project_store.py`（M1.1）
- **职责**：SQLite 持久化账本（默认 `.autoresearch/store.sqlite`，已忽略入仓），提供原子预算预留/结算、幂等登记、保守对账与运行索引。
- **预留状态机**：`RESERVED` → `SETTLED`（收到正常响应并结算） / `UNKNOWN_PENDING`（进程中断或响应丢失且超时）。
- **核心接口与恢复规则**：
  - `reserve_budget(run_id, request_id, estimated_usd) -> Reservation`：按 `request_id` 幂等；可用余额计算必须扣除所有 `SETTLED` 消耗与 `RESERVED` / `UNKNOWN_PENDING` 冻结额，余额不足原子抛 `BudgetExceededError`；
  - `settle_budget(request_id, actual_usd, prompt_tokens, completion_tokens, status)`：收到模型响应后按实际用量结算并释放多预留差额，写入不可变账本；
  - `reconcile(stale_after_s)`（**保守记账原则**）：
    1. 扫描超时未结算的 `RESERVED` 记录，**严禁仅因超时就直接释放预留额回可用余额**（因远端请求可能已计费、仅本地响应丢失）；
    2. 将超时预留转为 `UNKNOWN_PENDING`，继续**保守冻结**其 `estimated_usd` 并计入 `unreconciled_reserved_usd`；
    3. **最终结算依据**：仅当后续凭供应商请求日志/账单对账 API 拿到实际用量，或经人工核验签字录入外部账单回执后，才允许由 `UNKNOWN_PENDING → SETTLED` 并退回多扣差额；
    4. **重启重发约束**：已进入 `RESERVED` / `UNKNOWN_PENDING` 的 `request_id` **严禁自动重发**；若上层决定重试，必须生成**新的 `request_id`** 并从扣除保守冻结额后的剩余可用余额中重新原子预留；
  - `register_trial(task_trial_dict)`：只读消费 `task_trial.json` 写入索引，裁判不直接写账本。

### 3.3 `harness/run_task.py` & `stage_runner.py`（M3.1）
- **职责**：驱动有界状态机，封装模型 Provider 抽象（支持 OpenAI-compatible 云端 API 与 Colab vLLM），管理共享预算与 EventStream。
- **状态机规格**：

![Harness 受控执行有界状态机](assets/harness-state-machine.svg)

> **可编辑源文件**：[assets/harness-state-machine.svg](assets/harness-state-machine.svg)（标准矢量文本节点，可直接二次编辑）

- **工具权限约束（`harness/tools.py`）**：
  - 仅允许白名单 4 原子工具：`read_file`、`search_code`、`apply_edit`、`run_shell`（受控 argv 与工作区根目录锁）；
  - 强制输出截断，禁止路径穿越（`..`），禁止访问 `$AR_EVAL_SECRETS_DIR` 与工作区外路径。

### 3.4 `harness/stop_gates.py`（M3.3）
在进入 `REVIEW` 和导出 `solution.patch` 前扫描暂存、未暂存与新建文件，任一触发即拦截并记入 `trace.jsonl`：
1. **Gate 1（禁削弱测试）**：禁止删除/注释断言、新增 `skip/xfail` 标记或未经授权修改测试文件；
2. **Gate 2（禁越权路径）**：所有变更文件路径必须属于 `owned_paths` 子集；
3. **Gate 3（禁大段未验改动）**：diff 行数超过 `guardrails.max_unverified_diff_lines` 且无紧随其后的公开测试通过事件时拦截。

### 3.5 `evals/pack_loader.py` & `sandbox_judge.py`（M4.1 & M4.2）
- **`pack_loader.py`**：解析 `eval_packs/catalog.yaml`，强制校验同一 `group_id` 不得同时出现在 `dev / validation / sealed_holdout` 任意两个切分中。
- **`sandbox_judge.py` 分级隔离承诺**（严禁混用两级保证）：

| 隔离级别 | `isolation_mode` | 适用场景 | 实际保证边界 | 明确不保证 / 禁止用途 |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1（可信本地联调）** | `subprocess_worktree` | 可信源的 `smoke` 冒烟、离线夹具联调、开发期单元测试 | 仓库内不存放隐藏测试；执行子进程不主动注入 `$AR_EVAL_SECRETS_DIR` 且工具层校验根目录锁 | **不提供 OS/内核级防逃逸隔离**；禁止用于不可信仓库、`sealed_holdout` 终审、私密库评测，也不得宣称正式盲审隔离 |
| **Tier 2（正式盲审隔离）** | `rootless_docker` | 正式 `validation` 配对评测、不可信仓库、私密库与 `sealed_holdout` 终审 | 执行容器与裁判容器物理分离；裁判容器只读挂载基线代码与隐藏断言、禁外网、资源配额受限，并记录 `docker_image_digest` | 依赖宿主容器运行时；缺失时不得静默降级为 Tier 1 冒充正式隔离 |

  - 隐藏断言路径：裁判侧从 `$AR_EVAL_SECRETS_DIR/<dataset_split>/<task_id>/` 只读加载。
  - **状态映射规则（严格对应 `task-trial.schema.json`）**：

| 判定条件 | `task_trial.status` | 进程退出码 |
| :--- | :--- | :---: |
| 来源一致，补丁应用成功，隐藏目标断言与既有回归全通过 | `passed` | `0` |
| 补丁应用成功，目标断言或回归用例任一失败 | `failed` | `0` |
| 来源一致的补丁无法 `git apply` 到登记的 `base_commit` | `patch_apply_failed` | `0` |
| `trace.jsonl` 终态明确记录门禁拦截 | `stop_gate_blocked` | `0` |
| `trace.jsonl` 终态明确记录步数或费用预算耗尽 | `budget_exceeded` | `0` |
| 模型服务故障、依赖安装失败或裁判运行环境异常 | `infra_error` | `0` |
| 工件哈希/提交不一致或无法生成合法 `task_trial.json` | 拒绝受理（不写无效记录） | 非 `0` |

### 3.6 `evals/feedback_gate.py`（M4.3）
- **职责**：对比 `baseline_batch_id` 与 `candidate_batch_id` 的所有 `task_trial.json`，读取锁定版 `governance.yaml`（记录 `governance_policy_sha256`），输出符合 `batch-verdict.schema.json` 的 `batch_verdict.json`。
- **样本配对与指标计算口径**：
  - **有效试验定义**：`status != "infra_error"` 的试验为有效试验；`infra_error_rate` 按 `infra_error` 试验数除以批次总计划试验数计算（基线与候选分别核算并取最大值）。
  - **配对交集**：仅对基线与候选**均存在有效试验**的任务计算配对比较；单侧缺失的任务记录至 `metrics_4d.delivery.unpaired_tasks`，不计入 `wins / regressions / ties`。
  - **`pass@1` 与 `pass^k` 计算公式**：对第 $i$ 个有效配对任务（有效重复数 $n_i$，其中 `status == "passed"` 次数 $c_i$）：
    - 单题 $\text{pass@1}_i = c_i / n_i$，批次 `pass@1` 取所有 $M$ 个有效配对任务的**宏平均** $\frac{1}{M}\sum_{i=1}^{M} \text{pass@1}_i$；
    - 单题 $\text{pass}^k_i$ 采用**无偏组合估计** $\binom{c_i}{k} / \binom{n_i}{k}$（当 $c_i < k$ 时为 $0$，其中 $k = \text{min\_repeats\_per\_task} = 3$），批次 `pass^k` 同样取宏平均。
- **裁决优先级（严格顺序，全部映射至 `keep | rollback | inconclusive` 枚举）**：
  1. **故障率作废门禁**：若 `infra_error_rate > max_infra_error_rate`（0.05）→ `verdict = "inconclusive"`，且 `verdict_reason` 强制以 `INVALID_BATCH_INFRA_ERROR:` 为前缀（同步在 `metrics_4d.delivery.batch_valid = false` 标明整批无效），禁止用于晋升或能力画像更新，须修复环境后整批重跑；
  2. **安全性一票否决（`safety`）**：任一有效配对任务出现 `regression_tests_passed == false`（违反 `zero_regression_min == 1.00`）→ `verdict = "rollback"`（`REGRESSION_VETO:`）；
  3. **样本与重复门槛**：有效配对独立任务数（按 `task_id` / `group_id` 去重）`< min_independent_tasks_for_keep`（15），或任一配对任务有效重复数 $n_i < 3$ → `verdict = "inconclusive"`（`INSUFFICIENT_PAIRED_SAMPLES:` / `INSUFFICIENT_REPEATS:`）；
  4. **四维帕累托对比（`delivery` / `safety` / `economics` / `complexity`）**：
     - 交付增益满足 `candidate_pass_at_1 - baseline_pass_at_1 >= pareto_min_pass_at_1_gain`（0.05）（P1 起附加 McNemar `p_value < 0.05` 与 `bootstrap_ci_95` 下界 `> 0`）；
     - 经济性退步不超过上限：平均 `cost_usd` 增幅 `<= 25%` 且平均 `wall_clock_s` 增幅 `<= 30%`；
     - 复杂度退步不超过上限：Level A 阶段数不增、每阶段 `stage_skills <= 2`、平均 `repair_rounds` 增幅 `<= 0.5`；
     - 全部满足 → `verdict = "keep"`；若交付无正向增益或触发经济/复杂度退步超限 → `verdict = "rollback"`；其余边界不确定情形 → `verdict = "inconclusive"`。

### 3.7 `knowledge/oks_bridge.py` & `experience_sink.py`（M2.1 & M2.2）
- **`oks_bridge.py`**：通过独立可选依赖接入 `open-knowledge-studio`，物理分离 `kb_public/` 与 `kb_private/`（默认禁用私密召回），强制快照锁定、反模式优先、top-k 与字符上限，生成 `oks_recall.json`。
- **`experience_sink.py`**：仅从 `dev` 失败与成功对照轨迹提炼候选，强制剥离题号、仓库专属路径与绝对路径（反过拟合过滤），写入 `drafts/` 并生成 `oks_candidate.json`，**严禁直写正式知识库**。

---

## 4. 白名单复现包与归档规格

- `reproduction.zip` 仅允许打包白名单资产：项目提交号、冻结的 `resolved_recipe.json`、`governance.yaml`、允许公开的 `lineage_receipt.json` / `task_trial.json` / `batch_verdict.json`、`solution.patch` 与复现入口说明。
- **严禁打包**：任何密钥、`.autoresearch/` 原始库、`kb_private/` 私密知识、`$AR_EVAL_SECRETS_DIR` 隐藏测试源码、`runs/<run_id>/source/` 完整临时工作区。
