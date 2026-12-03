# Delaware HMDA 保存预测复算与原件回读

研究问题是固定留出集上，验证集选定方案的组间误差差距与女性组漏判率各如何变化。入口 `data.fairlearn-hmda-saved-score` 绑定 `fairlearn-hmda-saved-holdout-v1`。原研究使用 Fairlearn 固定版本生成预测。本次新项目直接从保存的二值预测独立复算，额度是一项本地评分，实跑用了另一次证据读取，新增拟合和模型调用均为零。 [研究设计与原拟合](p3-fairlearn-cross-dataset-20261123.md) · [Fairlearn 代码与 MIT 许可](https://github.com/fairlearn/fairlearn/tree/2fa7fec1eb2bb3b1adb34d8e41061a1940539533)

## 两轮记录

第一轮按三套预测分别计算两组各四格混淆计数和总计。原 CFPB 披露有 41,834 条记录。固定纳入 38,515 条有 `applicant_sex` 代码 1 或 2 的记录，留出 13,481 条，其中女性组 5,031 条、男性组 8,450 条。获批并放款或获批未接受用标签 0，拒绝用标签 1。捕获时逐条核对留出行的原标签和分组。留出行号顺序的 SHA-256 是 `d772215fb5f30ed21fe44562ef1d08961491d35cd79430842dcb9e9ce48e1a4c`。 [CFPB 原始下载](https://ffiec.cfpb.gov/v2/data-browser-api/view/csv?states=DE&years=2019&actions_taken=1%2C2%2C3)

| 保存方案 | 两组最大误差差距 | 误报率差 | 漏判率差 | 整体平衡准确率 | 女性组漏判率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Unmitigated | 0.061670 | 0.035724 | 0.061670 | 0.713430 | 0.252766 |
| ExponentiatedGradient | 0.037471 | 0.001565 | 0.037471 | 0.709776 | 0.274043 |
| ThresholdOptimizer | 0.028016 | 0.023458 | 0.028016 | 0.708996 | 0.319149 |

归档验证选中的 ExponentiatedGradient 在这一留出集缩小最大差距 2.420 个百分点，平衡准确率下降 0.365 个百分点，在预设 1.5 个百分点容差内。女性组实际拒绝的 1,175 条记录中，模型漏判从 297 条增至 322 条，漏判率增加 2.128 个百分点。ThresholdOptimizer 留出差距更小且女性组漏判更多，验证集已冻结的选臂继续用于这次比较。

第二轮依据女性组漏判率与组间差距的变化读取同一份 `validation.json`。第 2–19 行说明三臂验证结果和准确率门槛，第 166–172 行保存选中项，epsilon 为 0.02，内部索引为 10。工作台的原件下载返回完整归档字节。旧 UCI 报告留在项目作为历史背景。把旧报告文档 ID 与 HMDA 原件 SHA 配对会返回 `INVALID_SOURCE_SELECTION`。将真实 UCI 数据文件交给 HMDA 捕获，或将旧验证结果填入 HMDA 封装并重算外层指纹，均返回 `EVIDENCE_CHANGED`。待补证据是同口径独立年份留出及女性组实际拒绝分母和漏判率区间。

## 固定输入与复跑

源数据 SHA-256 为 `ec8d26fd94bc38a9e5c2a5f0db47c9488054c66586159f61121e4aab222fb259`。本地小归档原件包括 `design.json`、`test-predictions.csv`、`validation.json` 和 `metrics.json`。封装器校验文件完整字节数和 SHA-256。HMDA 验证原件 SHA-256 为 `d99232ab5be8bc04659a771062801ed39c21e770f049ecf35f6f2fc717576450`。 [四份归档的固定身份](../../../src/autoresearch/fairlearn_hmda_adapter.py)

先准备原研究的四份归档和 CFPB 披露，以及旧研究的 UCI 原始 XLS 与日期种子留出验证记录。下列命令以工作台环境运行，源档与导出目录保留在被 Git 忽略的 `runs/`。 [独立 HMDA 原归档生成命令](p3-fairlearn-cross-dataset-20261123.md#linux-复跑) · [旧 UCI 原研究](w04-fairlearn-credit-loan-20261122.md)

```bash
hmda_run=runs/fairlearn-hmda-20261123
hmda_native=runs/fairlearn-hmda-native-20261123
uci_xls="runs/fairlearn-credit-20261122/default of credit card clients.xls"
uci_date_seed=runs/fairlearn-credit-20261122/holdout-seed-new
python -B scripts/run_fairlearn_hmda_native.py prepare \
  --archive "$hmda_run/primary" --disclosure "$hmda_run/hmda-delaware-2019.csv" \
  --uci-disclosure "$uci_xls" --uci-validation "$uci_date_seed/validation.json" \
  --output "$hmda_native"
python -B scripts/run_fairlearn_hmda_native.py run --output "$hmda_native"
python -B scripts/run_fairlearn_hmda_native.py replay --output "$hmda_native"
```

`design.json` 保存固定输入与负例结果，`verification.json` 和 `verification-replay.json` 保存两轮行动、检索证据与额度。独立进程复跑原请求后，项目状态、报告清单和行动产物指纹保持一致。工作台报告以 JSON、Markdown 和 PDF 导出。

Linux 实跑项目 `project-0c732f86038042739a75c4c35e282730`，运行 `run-767e32341bfa429dba2cb25541ba0bd3`。评分产物 `edb330a447b7fbd99f780b66d1ed48e466f01fc73e5bda5255018fd02e4104bc`，证据登记 `1790c3ca3dcd52a0a6d8bc6e4ff6a811b5faa21cc56d062e41a95c3ba01d65c5`。工作台依赖为 Python 3.12.14、NumPy 2.2.6、SciPy 1.18.1、scikit-learn 1.8.0、h5py 3.16.0 和 ReportLab 4.4.9。
