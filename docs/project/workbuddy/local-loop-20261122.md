# M4 配方接入与 GovInfo 本地两轮验收

2026-11-22 · 基线 `73e848e` · 本地工作区

## M4 官方评分进入项目控制器

`forecast.m4-hourly-recompute` 复用原项目、控制器、配方编译、预算和报告。每个项目固定一份公开提交及评分器 `datasetsforecast 1.1.0`。训练、测试、元数据与 Naive2 ZIP 原字节封存。预测归档覆盖多个频率，项目按上游 Hourly 选择规则提取 414 条序列，保留原归档和投影的指纹。评分在独立临时目录执行。

| 提交 | SMAPE | MASE | OWA |
| --- | ---: | ---: | ---: |
| ESRNN 118 | 9.328443 | 0.893046 | 0.440163 |
| FFForma 245 | 11.505702 | 0.818598 | 0.483841 |

两次项目评分和两次 `m4_upstream_recompute.py --offline` 均正常退出，指标、差值和容差判断一致。直接复核两次适配器均未触发下载。重放保持原子请求和原状态，各耗用 1 次工具。两个报告的 PDF、Markdown、JSON 和输入包摘要逐项核对。详细记录位于本机 `runs/w03-m4-project-3tgjsb9p/comparison-verification.json`。

```powershell
$m4Input = "runs/m4-upstream-20261121/data/m4/benchmarks/submission-118.zip"
$source = "runs/my-m4-input/source.json"
$project = "runs/my-m4-project"
./.venv/Scripts/python.exe -B scripts/run_research_project.py prepare-source --method forecast.m4-hourly-recompute --input $m4Input --output $source
$state = ./.venv/Scripts/python.exe -B scripts/run_research_project.py create --method forecast.m4-hourly-recompute --source $source --workspace $project --goal 'Recompute ESRNN 118 M4 Hourly scores' --budget-ref 'local:approved-benchmark-check' --max-tool-calls 1 | ConvertFrom-Json
./.venv/Scripts/python.exe -B scripts/run_research_project.py advance-recipe --workspace $project --request-id m4-score --recipe examples/research-recipes/m4-hourly-official-score.json --expected-state-version $state.state_version
./.venv/Scripts/python.exe -B scripts/export_project_report.py --workspace $project --output runs/my-m4-report
```

重放使用相同配方、原请求 ID 和原状态版本。来源和报告包含本地输入，原数据与预测归档的再分发条款仍待定位。上游公布分数仅用于评分复算。 [上游库说明](https://nixtlaverse.nixtla.io/datasetsforecast/m4.html) · [资料来源核对](w03-windows-entry-20261122.md#m4-离线评分)

## GovInfo 两轮与出处回查

取得固定 2025 年 Title 17 Volume 1 的 XML，原件 5,240,411 字节，SHA-256 为 `21fee0a14def642be08efa12d6a35dc3fb36bd606c73379b9b2600f5fda3e897`。XML 有 33 个 PART 元素、757 个 SECTION，条文号无重复。派生表每行对应一条 SECTION，按条文号前缀归入 32 组，统计 `P` 与 `GPOTABLE` 元素数。派生表只存标识和计数。 [官方 XML](https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml) · [GovInfo 使用政策](https://www.govinfo.gov/about/policies)

1. 启动一个有界本地批次，前置只允许表格质量审计与分组质量核对。主审计发现 `paragraph_count=0` 的记录后，控制器重新检查候选，自动执行分组核对，定位到 44 条、15 组。零是 XML 元素计数。
2. 重放批次保持原状态与 2 次工具计数。另由操作者明确登记 § 19.01 标题选区，执行一次来源读取并从 FTS 回查到 1 条引用。来源读取重放保持原状态和 1 次来源额度。该选区只解释这一个保留条文。
3. 同一来源包另开工程对照，按已有 `tabular-group-first` 配方完成相同的两次工具行动。两边主统计和分组结果一致。这是事后工程对照，未观测到差异。

回执位于本机 `runs/w05-govinfo-title17-6j4pp2b3/` 的 `metadata-pilot-receipt.json`、`metadata-fixed-comparison.json` 和 `metadata-managed-report.json`。研究页实际检查了全页及顶部、画布、方法区三个视口。画布有两次统计行动、来源读取和反馈。默认要越过设计表单才能看到画布，适应全图后文字偏小，批次选择理由要到回执查。禁写启动时尚有一条 staged 计划状态请求返回 405。

## 验收进度

| 交付 | 结果 | 验证 |
| --- | --- | --- |
| 项目内复算 M4，恢复、额度和报告 | 通过 | `prepare-source/create/advance-recipe/status` 和 `export_project_report.py` 两份提交均退出 0。复核回执记录六个值、零下载、原 ID 和文件摘要。 |
| 本地真实数据按反馈执行第二步和检索出处 | 通过 | `LocalWorkbench.batch` 两步完成，`ProjectController.advance` 读取已登记选区，`ResearchProject.knowledge` 回查一条。原 ID 和额度核验通过。 |
| 独立检索基准和赛题二完整平台闭环 | 待验收 | Title 17 原件已落盘，W05 尚需标注、评价协议和样本量。AgentArts 接入暂缓，累计预算余额待核。 |

本轮模型调用、排名调用和新增现金均为 0。GovInfo 数据已有本地结构审计回执。W05 原卡校验退出 2，R13 的 RM3 原查询词保留策略待决定，签字栏为空。候选语料的题标和样本规划后续单独冻结。AgentArts 上的两轮自主规划尚待执行。WorkBuddy 三小时自动化仍暂停。
