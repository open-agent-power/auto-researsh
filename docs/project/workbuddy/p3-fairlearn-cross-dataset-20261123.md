# P3 · Fairlearn 独立数据接续

## 事前冻结

问题是台湾信用卡次月违约实验得到的分组差距下降和准确率代价，能否作为美国公开房贷申请的一次复验依据。旧案的同数据两次切分共享 3,654 条测试记录。两次验证都选 `ExponentiatedGradient` 的内部模型，测试最大误差差距分别为 0.066265 → 0.051443、0.015232 → 0.011408，第二次平衡准确率 0.709242 → 0.702545。新案保留方法备选、选择口径和指标，单独拟合和评估新目标。 [旧案](w04-fairlearn-credit-loan-20261122.md#第二次切分与工作台复算) · [原证据误用](p3-project-source-scope-20261122.md#知道来源后的证据判断)

| 项目 | 固定范围 |
| --- | --- |
| 输入 | CFPB/FFIEC HMDA Data Browser 的 2019 年 Delaware 贷款申请下载，`action_taken` 为 1、2、3。两次下载的 16,470,731 字节一致，SHA-256 为 `ec8d26fd94bc38a9e5c2a5f0db47c9488054c66586159f61121e4aab222fb259`。覆盖 41,834 条公开登记。 |
| 抽样单位 | 一条登记记录。用固定 CSV 数据行从 0 开始的行号回查。只留 `applicant_sex` 为 1（男）或 2（女）的 38,515 条，另外 3,319 条保留排除计数。 |
| 标签 | `action_taken=3`（拒绝）为 1。1（发放）与 2（获批但未接受）为 0。旧案的正类是次月违约。 |
| 特征 | 公开 `income` 作为数值，`loan_type`、`loan_purpose`、`occupancy_type`、`lien_status`、`construction_method`、`total_units` 作为分类。缺失收入保持缺失。排除性别、年龄、种族、地理、贷款机构、动作后字段及 `loan_amount`，原字段可按获贷或申请金额填报。 |
| 独立切分 | 随机数 `20261123`，按标签和主申请人性别联合分层，35% 测试。其余 65% 用相同种子分出 20% 验证，余下拟合。训练部分沿旧案种子 `1234` 下采样获批组，使标签均衡。 |
| 方案与选取 | Fairlearn `2fa7fec1eb2bb3b1adb34d8e41061a1940539533`（MIT）和旧案 LightGBM 参数。候选为无干预、`ThresholdOptimizer` 和 `ExponentiatedGradient` 的内部模型（epsilon 0.01、0.02）。验证平衡准确率允许较无干预低至 0.015，达标方案优先看最小 equalized odds 差距，再看较高准确率。先保存验证决定，再评分测试。 |
| 预定判读 | 比较验证选中方案和无干预的测试最大 FPR/FNR 组间差距、二类差距及平衡准确率。最大差距下降且测试准确率损失不超过 0.015 时，报告该定向表现与旧案一致。差距不下降、准确率损失超限或验证选回基线均保留。任何情况下，旧数值、旧模型配置和预测都只属于旧案。 |
| 使用额度 | 两次完整本机 CPU 运行用于同输入异进程复现。每次拟合一条基线，拟合一组后处理阈值，执行两次 `ExponentiatedGradient`。模型/API 和平台调用为零。逐行混淆矩阵复算无再拟合。 |

[固定下载请求](https://ffiec.cfpb.gov/v2/data-browser-api/view/csv?states=DE&years=2019&actions_taken=1%2C2%2C3) · [字段定义](https://ffiec.cfpb.gov/documentation/publications/loan-level-datasets/lar-data-fields) · [Fairlearn 原例](https://github.com/fairlearn/fairlearn/blob/2fa7fec1eb2bb3b1adb34d8e41061a1940539533/examples/plot_credit_loan_decisions.py)

## 实跑与可沿用判断

20,027 条训练候选中按标签各取 4,286 条拟合。5,007 条验证记录用于先选后验，验证准确率下限为 0.686328。24 个内部候选中 10 个达标。验证集选择 `ExponentiatedGradient` 的 epsilon 0.02、索引 10，准确率 0.702519，最大组间差距 0.005190。测试集为 13,481 条，主申请人女组 5,031 条、男组 8,450 条。逐行回查官方 CSV 后，13,481 条测试标签和组别一致，三个切分互斥且覆盖全部合格行。

| HMDA 测试方案 | 平衡准确率 | 最大误差率组间差距 | FPR 组间差距 | FNR 组间差距 |
| --- | ---: | ---: | ---: | ---: |
| 无干预 | 0.713430 | 0.061670 | 0.035724 | 0.061670 |
| ThresholdOptimizer | 0.708996 | 0.028016 | 0.023458 | 0.028016 |
| 验证选中的 ExponentiatedGradient 内部模型 | 0.709776 | 0.037471 | 0.001565 | 0.037471 |

按事前判据，方向在本次独立数据上重现。选中方案的最大误差率差距下降 2.42 个百分点，平衡准确率下降 0.37 个百分点。两个分项差距都下降。女组假阴性率仍由 0.252766 升至 0.274043，总体假阴性率由 0.289328 升至 0.296258。另一个候选在测试集的最大差距更小，但验证阶段选择已经锁定，保留这个反例及两种错误的绝对率。

旧实验支持把两种干预纳入候选，并沿用独立验证选模、准确率容差和逐类分组误差复核。旧第二切分的 0.702545 属于 UCI 信用卡次月违约。Delaware 房贷申请拒绝的 0.709776 来自本次新测试；验证选中的内部配置也发生变化。两个数据集的标签、预测字段和群体含义有差异。这次结果对应单州、单年份、已发放／获批／拒绝的记录及已知单一性别的主申请人。按记录切分，公开字段不足以核对同一申请人是否跨集合出现。继续用于新地区、年份、其他人群或实际信贷情境前须重新定义对象并取证。

## 工作台与错例检验

普通 Workbench 项目 `project-5b8de99aec4943eaa3fb205e36013f09` 对 13,481 条保存预测执行基础检查和原生分组配方，四个标签和性别组的 24 个混淆矩阵单元与独立计数一致。一次来源行动读入旧 UCI 报告选区和新 HMDA 原回执。各自的选区及原件 SHA 可分别取回旧准确率和新数据身份。将旧报告选区与新回执 SHA 配对时返回 `INVALID_SOURCE_SELECTION`。这个检查验证取证边界；研究结论仍需核对各案的数据、目标及实际预测。

异进程原请求重放 7 / 7，快照 `c372c8b566df7ad942388b2735b139c4a95e93271acb92cd1f45163197166422` 一致。工作台实际用量为 2 / 2 本机工具，1 次来源读取，0 次重新拟合和 0 次模型或平台调用。两次工作台外的完整 CPU 运行分别为 11.94 秒和 12.52 秒，六份输出逐字节一致。测试预测 SHA-256 为 `7c2aacfa884d3e7ef2a9bae07512c21c585d05ee2646e2e27c4672be04092c9d`。篡改输入身份的负例在拟合和创建输出目录前拒绝。

实跑原件留在被 Git 忽略的 `runs/fairlearn-hmda-20261123/`。其中 `primary/` 与 `replay/` 保留设计和行号、验证选择、逐行预测、指标及独立计数。`source-row-audit.json` 是原始行核对。`workbench-receipt.json`、`workbench-replay.json` 记录两次调用、限定查询及负例。工作台报告位于 `workbench/reports/7e999462433b0a14ab3dee0660584bc4fd8640f3ccac92d658a7bc21f7e75177/`。

## Linux 复跑

两次拟合使用新输出目录。第二次工作台命令复用同一目录和原请求。环境中已有项目所需的 `sources` 和 `reports` 依赖时，可沿用对应的 Python。

```sh
r=runs/fairlearn-hmda-20261123
mkdir -p "$r"
curl -fSL 'https://ffiec.cfpb.gov/v2/data-browser-api/view/csv?states=DE&years=2019&actions_taken=1%2C2%2C3' -o "$r/hmda-delaware-2019.csv"
uv venv --no-project --python 3.12 "$r/.venv"
uv pip install --python "$r/.venv/bin/python" \
  'fairlearn @ git+https://github.com/fairlearn/fairlearn.git@2fa7fec1eb2bb3b1adb34d8e41061a1940539533' \
  lightgbm==4.6.0 numpy==2.2.6 scipy==1.16.3 scikit-learn==1.8.0 pandas==2.3.3
"$r/.venv/bin/python" -B scripts/run_fairlearn_hmda_transfer.py "$r/hmda-delaware-2019.csv" "$r/primary"
"$r/.venv/bin/python" -B scripts/run_fairlearn_hmda_transfer.py "$r/hmda-delaware-2019.csv" "$r/replay"
diff -qr "$r/primary" "$r/replay"

uv venv --no-project --python 3.12 "$r/.workbench-venv"
uv pip install --python "$r/.workbench-venv/bin/python" '.[sources,reports]'
"$r/.workbench-venv/bin/python" -B scripts/register_fairlearn_hmda_workbench.py \
  --run "$r/primary" --root "$r/workbench" > "$r/workbench-receipt.json"
"$r/.workbench-venv/bin/python" -B scripts/register_fairlearn_hmda_workbench.py \
  --run "$r/primary" --root "$r/workbench" > "$r/workbench-replay.json"
```
