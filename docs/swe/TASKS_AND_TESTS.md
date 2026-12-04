# Auto Research — 软件工程全生命周期任务清单与单元测试规划

> **版本**：v0.4.1  
> **分工约定**：主线 A（李昱鹏：执行底座、护栏与批跑） / 主线 B（陈向东：配方、账本、知识与独立裁判）  
> **配套文档**：产品需求见 [PRD.md](PRD.md)，技术规格见 [SPEC.md](SPEC.md)

---

## 1. 开工前需登记的决策项（D-01 ~ D-05）

| 编号 | 决策事项 | 建议默认方案 | 登记时机 |
| :--- | :--- | :--- | :--- |
| **D-01** | 首题与交接基线 | 沿用 `more_itertools_exactly_n_negative`（题目基线 `9c5c8676c4a16238af48c494cf66a6a4e4fc5286`），主线 A 交付执行侧，主线 B 独立裁判与复验。 | Sprint 1 启动 |
| **D-02** | 模型后端与预算 | 默认使用 **Google Gemini API**（OpenAI 兼容端点 `https://generativelanguage.googleapis.com/v1beta/openai/`，环境变量 `GEMINI_API_KEY` / `GOOGLE_API_KEY`，默认模型 `gemini-3.5-flash-lite`）；同时保留 OpenAI-compatible/vLLM 切换能力；单次上限 \$0.50、24 步。 | Sprint 1 启动 |
| **D-03** | 仓外隐藏断言协议 | 保留 `dataset_split=smoke`，裁判从 `$AR_EVAL_SECRETS_DIR/smoke/<task_id>/` 加载隐藏断言，执行侧不可见。 | Sprint 1 启动 |
| **D-04** | 批跑算力与续跑口径 | 冻结模型快照、单批预算与归档位置；按 `任务 × 配置 × 重复序号` 分配位置，续跑仅补未完成槽位。 | Sprint 3 前 |
| **D-05** | CP2–CP3 样本与对照 | 10–15 Python 题（按 `group_id` 划分）+ 1 Java 17 锚点，四基线每题 3–5 次重复；15 题门槛与 5% 故障率按 `governance.yaml` 执行。 | Sprint 4 前 |

---

## 2. 周期性任务与交付清单（Sprint 1 ~ Sprint 6）

> 状态标记：**已完成 / 部分完成 / 待做 / 受阻**。每次验收及每个周期工作完成后，须补齐对应提交号或 `run_id`，并同步增量更新[飞书协同主文档](https://bcntk7dgswe2.feishu.cn/docx/SvkSdqSuNomEtyxzq27ccxLPnsd)（`SvkSdqSuNomEtyxzq27ccxLPnsd`）。

### Sprint 1（W1–W2）｜CP0 首题独立裁判闭环
| 编号 | 任务与主责 | 当前状态 | 验收交付物 |
| :--- | :--- | :--- | :--- |
| **S1-01** | 远端 CI 门禁搭建 · A/B | 已完成 | 已上线 `.github/workflows/swe-ci.yml`（`5f33ee6`），隔离环境 `.[dev,harness]` 54/54 全量通过（21 项 `tests/swe` + 33 项 CP0 契约与执行测试） |
| **S1-02** | 解除 `run_task` 单供应商硬编码 · A | 已完成 | 已实装 `harness/providers.py` 与一键部署脚本 `scripts/colab_qwen_deploy.ipynb`（`5f33ee6`、`615fa65`、`2c5a4d4`、`bc3bb0e`），支持 Gemini 默认后端与通用 OpenAI-compatible/vLLM |
| **S1-03** | 通用 `recipe_engine` + `pack_loader` · B | 已完成 | 已实装 `core/recipe_engine.py` 与 `evals/pack_loader.py`（`dc9356f`），通过确定性冻结、防覆盖与 Group Split 跨切分防泄漏单测 |
| **S1-04** | 独立 `sandbox_judge` 实现 · B | 已完成 | 已实装 `evals/sandbox_judge.py`（`dc9356f`），覆盖 6 种 `status` 映射、Tier 1/2 分级隔离拦截与跨文件 SHA-256 核验，产出过 Schema 的 `task_trial.json` |
| **S1-05** | 新版四态实跑与第二人复验 · A 跑 / B 验 | 部分完成（待 B 复验） | A 线已完成 Google Gemini (`gemini-3.5-flash-lite`) 真实四态跑通 `cp0-gemini-20261204-03`（9 次请求、2 行最小补丁、`sandbox_judge` 判定 `passed`、`validate_contracts --run-dir` 全过）；待向东在独立环境完成第二人复验签字 |

### Sprint 2（W3–W4）｜CP1 护栏、原子账本与 OKS 接入
| 编号 | 任务与主责 | 当前状态 | 验收交付物 |
| :--- | :--- | :--- | :--- |
| **S2-01** | 三条代码级 `stop_gates` · A | 待做 | 禁削弱测试 / 禁越权路径 / 禁大段未验改动，负例 100% 拦截报告 |
| **S2-02** | 有界修复与连续失败硬重置 · A | 待做 | 达阈值自动 `git reset --hard`、清上下文、保留失败摘要与预算累计 |
| **S2-03** | SQLite 原子账本 `project_store` 与 `reconcile` · B | 待做 | 原子预留/结算、`request_id` 幂等、进程中断对账恢复验收记录 |
| **S2-04** | OKS 双库隔离 `oks_bridge` · B | 待做 | 公开/私密双库分离、默认禁私密召回、快照锁定，生成 `oks_recall.json` |
| **S2-05** | 白名单 `reproduction.zip` 导出器 · B | 待做 | 另一人在干净环境一键复验通过，确认不含秘密与临时源码 |

### Sprint 3（W5–W6）｜CP1 收尾与 CP2 题池 + 批跑底座
| 编号 | 任务与主责 | 当前状态 | 验收交付物 |
| :--- | :--- | :--- | :--- |
| **S3-01** | 自建极简 4 工具执行循环 · A | 待做 | 摆脱 `mini-swe-agent` 过渡依赖，原生兼容云端 API 与 Colab vLLM |
| **S3-02** | `colab_batch_run.py` 断连续跑与归档 · A | 待做 | 无人值守多轮批跑 + 断连重启无重复扣费/无重复计入试验 |
| **S3-03** | 10–15 Python 题 + 1 Java 17 锚点 · B | 待做 | 冻结 `catalog.yaml`（严格 Group Split），仓外隐藏断言逐题核验 |
| **S3-04** | 四维聚合与批裁决 `feedback_gate` · B | 待做 | 输出 `batch_verdict.json`，覆盖 `keep / rollback / inconclusive` 与 5% 故障作废分支 |

### Sprint 4（W7–W8）｜CP2 Pilot 与 CP3 首轮 Level A 自进化（P0 收官）
| 编号 | 任务与主责 | 当前状态 | 验收交付物 |
| :--- | :--- | :--- | :--- |
| **S4-01** | 四基线配对 Pilot + 3 参数敏感度 · A 跑 / B 核 | 待做 | 固定模型 + `temp=0` 四基线对照报告与三参数敏感度结论 |
| **S4-02** | 透明能力路由 `capability_router` · B | 待做 | 从 Pilot 实测生成版本化能力画像与 2–5 条确定性规则，CP3 前冻结 |
| **S4-03** | `experience_sink` 经验提炼与人工晋升 · B / 双方审 | 待做 | 从 `dev` 失败日志反过拟合过滤至 `drafts/`，人工审核晋升形成 `Recipe v2` |
| **S4-04** | `validation` 配对裁决与 `sealed_holdout` 终审 · A/B | 待做 | 首份正式 `batch_verdict.json`（含诚实的负迁移/退步或 `keep` 终审复现包） |

### Sprint 5–6（W9–W12）｜P1 需求澄清（S1 FRAME）与增量功能交付
| 编号 | 任务 | 验收交付物 |
| :--- | :--- | :--- |
| **S5-01** | `S1 FRAME` 阶段与 `spec.json` 契约 | 自然语言需求 → 规格与验收断言草案，歧义停止条件与人工确认记录 |
| **S5-02** | `R-SWE-01-FEATURE-DELIVERY` 配方与原子 `skills/` | 需求到代码+测试的端到端独立裁判闭环 |
| **S5-03** | 30–50 道需求任务池 + McNemar / Bootstrap 95% CI | 统计显著性评测报告与首批覆盖需求+修复双场景的 SWE Recipe 族 |

---

## 3. 分层单元测试规范与矩阵

### 3.1 测试运行命令与隔离约定
所有软工引擎测试统一打 `@pytest.mark.swe_engine` 标记（与现有研究平台 350+ 测试隔离）：

```powershell
# 日常开发秒级回归（软工引擎专项，独立于原平台 tests/*.py）
pytest -q --strict-markers tests/swe

# 原有 CP0 专项回归
pytest -q tests/test_check_imports.py tests/test_contracts.py tests/test_harness_tools.py tests/test_harness_budget.py tests/test_harness_stages.py tests/test_prepare_first_repair.py

# 架构防火墙与契约校验（每次提交必跑）
python scripts/check_imports.py
python scripts/validate_contracts.py --schemas-only
```

### 3.2 L0–L3 单元测试矩阵

| 层级 | 测试文件 | 核心正向用例 | 必测负向 / 边界用例 | 目标 Sprint |
| :--- | :--- | :--- | :--- | :---: |
| **L0 契约红线** | `tests/test_check_imports.py`（已有）<br>`tests/test_contracts.py`（已有）<br>`tests/test_contract_cross_refs.py` | 8 份 Schema 校验、源配方哈希与快照哈希双校验 | `harness` 反向导入 `evals`；任意篡改 `patch_sha256` / `recipe_content_sha256` / `resolved_recipe.json` / `run_id` 被拒 | Sprint 1 |
| **L1 核心引擎** | `tests/test_core_recipe_engine.py` | 同输入确定性冻结 `resolved_recipe.json` 与规范化哈希一致 | 缺失字段、夹带 `promotion_thresholds`、覆盖已有 `run_id` 目录被拒 | Sprint 1 |
| **L1 原子账本** | `tests/test_core_project_store.py` | 原子预留→结算→余额更新、试验索引登记 | 同 `request_id` 幂等且禁重发；余额不足原子拒绝；超时悬空预留转 `UNKNOWN_PENDING` **保守冻结不释放**，仅凭外部账单/人工核验结算 | Sprint 2 |
| **L1 能力路由** | `tests/test_core_capability_router.py` | 版本化画像→确定性阶段模型映射与可解释理由 | 未知任务/超低预算显式降级或拒绝，不静默回落未登记模型 | Sprint 4 |
| **L2 执行底座** | `tests/test_harness_tools.py`（已有）<br>`tests/test_harness_budget.py`（已有）<br>`tests/test_harness_stages.py`（已有）<br>`tests/test_prepare_first_repair.py`（已有）<br>`tests/test_harness_providers.py` | 4 原子工具、路径锁、共享预算、多后端配置解析 | 路径穿越、缺失密钥、HTTP 4xx/5xx/超时归类 `infra_error` 且保留已写轨迹 | Sprint 1 |
| **L2 门禁重置** | `tests/test_harness_stop_gates.py`<br>`tests/test_harness_reset.py` | 合法最小补丁放行；达阈值干净重置并携摘要重规划 | 删断言/加 skip 被拦；越权暂存/未暂存/新建文件被拦；超行未验改动被拦；重置后预算不归零 | Sprint 2 |
| **L3 隔离裁判** | `tests/test_evals_pack_loader.py`<br>`tests/test_evals_sandbox_judge.py` | 干净打补丁+仓外隐藏断言→`passed`；区分 Tier 1/Tier 2 隔离模式 | 跨 split 仓库泄漏报错；6 种 `status` 全覆盖；哈希不匹配返回非零；Tier 2 缺失容器时禁静默降级为 Tier 1 | Sprint 1 |
| **L3 批裁决** | `tests/test_evals_feedback_gate.py` | 达标四维帕累托改进→`keep`；宏平均 `pass@1` 与无偏 `pass^k` 精确计算 | 任一既有回归→`rollback`；`infra_error > 5%`→`inconclusive`+`INVALID_BATCH_INFRA_ERROR`；单侧配对缺失/重复 `<3`/独立题 `<15`→`inconclusive`；费用增幅 `>25%` 或复杂度超限→`rollback` | Sprint 3 |
| **L3 知识层** | `tests/test_knowledge_oks_bridge.py`<br>`tests/test_knowledge_experience_sink.py` | 公开库反模式优先召回；候选写入 `drafts/` | 默认禁私密库；遵守 top-k 与字符上限；含题号/绝对路径的候选被过滤；严禁直写正式库 | Sprint 2 / 4 |
