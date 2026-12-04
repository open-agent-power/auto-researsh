# Auto Research — 软件工程引擎技术规格说明书（SPEC）

> **版本**：v0.4.1  
> **对应契约**：`contracts/*.schema.json`（v0.4 冻结版）  
> **配套文档**：产品需求见 [PRD.md](PRD.md)，任务与测试矩阵见 [TASKS_AND_TESTS.md](TASKS_AND_TESTS.md)

---

## 1. 总体架构与单向依赖防火墙

软件工程无头引擎位于 `src/autoresearch/`，划分为 4 大子系统、11 个核心模块，与原研究平台共用仓库但保持代码与测试边界隔离。

```mermaid
flowchart TB
    subgraph Core["core/（控制、配方与账本）"]
        PS["project_store.py<br/>SQLite 原子账本与索引"]
        RE["recipe_engine.py<br/>配方校验与冻结"]
        CR["capability_router.py<br/>能力画像与透明路由"]
    end

    subgraph Knowledge["knowledge/（OKS 薄适配层）"]
        OB["oks_bridge.py<br/>双库隔离受控召回"]
        ES["experience_sink.py<br/>反过拟合候选沉淀"]
    end

    subgraph Harness["harness/（无头受控执行引擎）"]
        RT["run_task.py / stage_runner.py<br/>状态机与模型后端适配"]
        TD["team_dispatcher.py<br/>派发契约与 Owned-Paths"]
        TL["tools.py<br/>4 原子工具与输出截断"]
        SG["stop_gates.py<br/>3 条代码级硬门禁"]
    end

    subgraph Evals["evals/（物理隔离裁判与裁决）"]
        PL["pack_loader.py<br/>catalog.yaml 与 Group Split"]
        SJ["sandbox_judge.py<br/>干净检出与隐藏测试裁判"]
        FG["feedback_gate.py<br/>四维帕累托与 Keep/Rollback"]
    end

    Core --> Contracts["contracts/ (8 份 v0.4 JSON Schema)"]
    Knowledge --> Contracts
    Harness --> Contracts
    Evals --> Contracts
    Evals -. "仅通过 runs/<run_id>/ 工件交接" .- Harness
```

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

### 2.3 跨文件一致性不变量
`sandbox_judge` 受理前必须核对以下关联字段，任一不一致直接拒绝受理（返回非零退出码）：
- `run_id` 在目录名、`task_input.json`、`lineage_receipt.json` 中完全一致；
- `recipe_content_sha256` 与 `resolved_recipe.json` 实际内容一致；
- `base_commit` 为 40 位 Git SHA 且与 `eval_packs/catalog.yaml` 登记一致；
- 若存在 `solution.patch`，其 SHA-256 必须与 `lineage_receipt.json` 记录一致。

---

## 3. 核心模块接口规格

### 3.1 `core/recipe_engine.py`（M1.2）
- **职责**：加载源配方 `recipes/.../*.json`，校验 `recipe.schema.json`，结合 `capability_router` 与任务元数据生成确定性的 `resolved_recipe.json`。
- **不变量**：
  - 同输入产生字节级一致的 `resolved_recipe.json` 与 `recipe_content_sha256`；
  - 拒绝任何包含 `promotion_thresholds` 字段的源配方；
  - 目标 `runs/<run_id>/` 已存在时拒绝覆盖。

### 3.2 `core/project_store.py`（M1.1）
- **职责**：SQLite 持久化账本（默认 `.autoresearch/store.sqlite`，已忽略入仓），提供原子预算预留/结算、幂等登记、断连对账与运行索引。
- **核心接口**：
  - `reserve_budget(run_id, request_id, estimated_usd) -> Reservation`：按 `request_id` 幂等；余额不足原子抛 `BudgetExceededError`；
  - `settle_budget(request_id, actual_usd, prompt_tokens, completion_tokens, status)`：释放差额并写入不可变账本；
  - `reconcile(stale_after_s)`：扫描崩溃残留悬空预留，回补可用额度并保留已发生消耗；
  - `register_trial(task_trial_dict)`：只读消费 `task_trial.json` 写入索引，裁判不直接写账本。

### 3.3 `harness/run_task.py` & `stage_runner.py`（M3.1）
- **职责**：驱动有界状态机，封装模型 Provider 抽象（支持 OpenAI-compatible 云端 API 与 Colab vLLM），管理共享预算与 EventStream。
- **状态机规格**：

```mermaid
stateDiagram-v2
    [*] --> PLAN: 只读工具集
    PLAN --> DISPATCH: approve_plan & 冻结 owned_paths
    DISPATCH --> BUILD: 授予 owned_paths 写权限
    BUILD --> VERIFY_REPAIR: 运行 public_test_cmd
    VERIFY_REPAIR --> BUILD: 失败且 failures < reset_threshold
    VERIFY_REPAIR --> HARD_RESET: 连续失败 == reset_threshold
    HARD_RESET --> PLAN: git reset --hard + 清空上下文 + 保留失败摘要
    VERIFY_REPAIR --> STOP_GATES: 公开测试通过
    STOP_GATES --> REVIEW: 3 条硬门禁全部放行
    STOP_GATES --> BUILD: 门禁拦截且预算未尽
    REVIEW --> [*]: 干净重放通过 -> 导出 patch & receipt
    PLAN --> [*]: 预算耗尽 / infra_error
    BUILD --> [*]: 预算耗尽 / 门禁终止
```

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
- **`sandbox_judge.py`**：
  - 隔离模式：`subprocess_worktree`（可信本地/冒烟）或 `rootless_docker`（不可信仓库、`sealed_holdout` 终审，记录 `docker_image_digest`）。
  - 隐藏断言路径：从环境变量 `$AR_EVAL_SECRETS_DIR/<dataset_split>/<task_id>/` 只读加载，执行侧进程严禁可见。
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
- **职责**：对比 `baseline_batch_id` 与 `candidate_batch_id` 的所有 `task_trial.json`，读取锁定版 `governance.yaml`（记录 `governance_policy_sha256`），输出 `batch_verdict.json`。
- **裁决优先级**：
  1. `infra_error_rate > max_infra_error_rate`（0.05）→ 标记批次无效并要求重跑；
  2. 任一任务 `regression_tests_passed == false`（违反 `zero_regression_min == 1.00`）→ 一票否决 `rollback`；
  3. 去重独立任务数 `< min_independent_tasks_for_keep`（15）→ 强制 `inconclusive`；
  4. 四维帕累托对比满足 `pareto_min_pass_at_1_gain >= 0.05`（P1 起附加 McNemar `p_value` 与 `bootstrap_ci_95`）且无不可接受成本/复杂度退步 → `keep`，否则 `rollback` 或 `inconclusive`。

### 3.7 `knowledge/oks_bridge.py` & `experience_sink.py`（M2.1 & M2.2）
- **`oks_bridge.py`**：通过独立可选依赖接入 `open-knowledge-studio`，物理分离 `kb_public/` 与 `kb_private/`（默认禁用私密召回），强制快照锁定、反模式优先、top-k 与字符上限，生成 `oks_recall.json`。
- **`experience_sink.py`**：仅从 `dev` 失败与成功对照轨迹提炼候选，强制剥离题号、仓库专属路径与绝对路径（反过拟合过滤），写入 `drafts/` 并生成 `oks_candidate.json`，**严禁直写正式知识库**。

---

## 4. 白名单复现包与归档规格

- `reproduction.zip` 仅允许打包白名单资产：项目提交号、冻结的 `resolved_recipe.json`、`governance.yaml`、允许公开的 `lineage_receipt.json` / `task_trial.json` / `batch_verdict.json`、`solution.patch` 与复现入口说明。
- **严禁打包**：任何密钥、`.autoresearch/` 原始库、`kb_private/` 私密知识、`$AR_EVAL_SECRETS_DIR` 隐藏测试源码、`runs/<run_id>/source/` 完整临时工作区。
