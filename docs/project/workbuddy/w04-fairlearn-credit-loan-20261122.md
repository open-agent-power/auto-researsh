# W04 · Fairlearn Credit Loan Decisions

## 固定源与实际入口

Fairlearn 版本 0.16.0.dev0，提交 2fa7fec1eb2bb3b1adb34d8e41061a1940539533，MIT。官方 gallery Python 源 blob 9838dbb08fbb8ac1b245430fb099f0ee10393535。原示例文件 SHA-256 为 5a2bf7eec1c91ca8963b8cacfb0bbaf9caf41a5533d5b853015875ecfcc1e3dc。UCI 的 I-Cheng Yeh《Default of Credit Card Clients》采用 CC BY 4.0，官方 XLS SHA-256 为 30c6be3abd8dcfd3e6096c828bad8c2f011238620f5369220bd60cfc82700933。原表 30,000 行，含 ID、23 个特征和下一月违约标签。 [固定示例](https://github.com/fairlearn/fairlearn/blob/2fa7fec1eb2bb3b1adb34d8e41061a1940539533/examples/plot_credit_loan_decisions.py) · [上游发布页](https://fairlearn.org/main/auto_examples/plot_credit_loan_decisions.html) · [UCI 数据卡](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients)

本机使用原仓库源安装到独立的 Python 3.12 环境，通过脚本将原示例的旧 HTTP 工作簿读取指向 UCI 官方 XLS 固定副本。原训练、随机数、干预、选模和指标代码未修改。主版本锁为 LightGBM 4.6.0、NumPy 2.2.6、SciPy 1.16.3、scikit-learn 1.8.0、pandas 2.3.3、Matplotlib 3.10.8、xlrd 2.0.2。

## 原版实跑

测试集为 10,500 条，其中女组 6,330 条、男组 4,170 条。原版按标签重采样后的训练集为 8,626 条。保留官方三种模型实际预测和各组混淆矩阵，两个隔离进程预测、指标及独立计数结果逐字节一致。

| 原版配置 | 总体平衡准确率 | Equalized odds 差距 | 假阳性率组间差距 | 假阴性率组间差距 |
| --- | ---: | ---: | ---: | ---: |
| 无干预 | 0.801682 | 0.122592 | 0.122592 | 0.111500 |
| ThresholdOptimizer | 0.761550 | 0.035814 | 0.002971 | 0.035814 |
| ExponentiatedGradient 内部模型 | 0.796910 | 0.086400 | 0.081480 | 0.086400 |

无干预的 ROC AUC 为 0.878223。独立复核从逐条预测重新计数 TP、TN、FP、FN，再算总体、组内和组间指标。三方在这组数据上的统计权衡和原发布示例对应。原示例该内部模型的 `epsilon` 为 0.01，索引为 14。

原例为教学演示，使用由测试标签和组别参与生成的合成 `Interest` 特征。内部候选先在同一个测试集排序再挑选。原版回执验证了工作流、数据与指标。 [合成特征](https://github.com/fairlearn/fairlearn/blob/2fa7fec1eb2bb3b1adb34d8e41061a1940539533/examples/plot_credit_loan_decisions.py#L209) · [原测试集选择内部模型](https://github.com/fairlearn/fairlearn/blob/2fa7fec1eb2bb3b1adb34d8e41061a1940539533/examples/plot_credit_loan_decisions.py#L983)

## ICT 独立验证选择

测试行沿用原例的 10,500 个 ID。剩余 19,500 行分为 15,600 条训练候选和 3,900 条验证数据，训练候选下采样为 6,900 条。去掉合成 `Interest`，基模型的特征也排除 ID、违约标签和 SEX。保留原 LightGBM 超参及 Fairlearn 两个方法。ThresholdOptimizer 实际使用 Sensitive Feature 分组计算阈值，也需要在预测时提供分组。

验证集将无干预平衡准确率减 0.015 作为性能下限，符合下限时优先选两组误差率最大差距较小的方案。11 个内部候选达标。验证集选择 ExponentiatedGradient 的 `epsilon=0.01`、索引 4，平衡准确率为 0.708847，组间差距为 0.016797。选择先落盘，再对测试行评分。

| 独立留出配置 | 测试平衡准确率 | 测试 Equalized odds 差距 | 假阳性率组间差距 | 假阴性率组间差距 |
| --- | ---: | ---: | ---: | ---: |
| 无干预 | 0.702330 | 0.066265 | 0.017571 | 0.066265 |
| ThresholdOptimizer | 0.693899 | 0.054019 | 0.021529 | 0.054019 |
| 验证集选择的 ExponentiatedGradient 内部模型 | 0.701873 | 0.051443 | 0.002507 | 0.051443 |

在本次固定切分及该组定义下，选中方案的组间差距减少 1.48 个百分点，平衡准确率下降约 0.046 个百分点。验证集的差距降幅大于测试集，尚待其他切分核验。原版与独立留出版本的输入特征、拟合行和选模分工均有变化，两套绝对指标不用于归因。两次适配运行的行清单、验证选择、三臂测试预测及独立混淆矩阵审计全都逐字节一致。

## 第二次切分与工作台复算

预先采用日期种子 `20261122`，在同一 UCI 数据集重抽分层测试集，再分训练和验证。保持模型种子和选择规则。两套测试集各 10,500 条，重叠 3,654 条。新切分独立执行两次，行清单、验证选择、逐行预测、指标和审计均逐字节一致。

| 切分 | 验证集选择 | 测试 Equalized odds 差距（无干预 → 选中） | 测试平衡准确率（无干预 → 选中） |
| --- | --- | --- | --- |
| 原例测试行 | ExponentiatedGradient，epsilon 0.01，内部模型 4 | 0.066265 → 0.051443 | 0.702330 → 0.701873 |
| 日期种子重抽 | ExponentiatedGradient，epsilon 0.01，内部模型 4 | 0.015232 → 0.011408 | 0.709242 → 0.702545 |

两次差距降幅约为 1.48 和 0.38 个百分点，平衡准确率代价约为 0.05 和 0.67 个百分点。第二次选中方案的假阳性率组间差距由 0.015232 降至 0.003617，假阴性率组间差距由 0.005303 升至 0.011408。整体最大差距降低的同时，一类错误的差距上升。下一轮评测需要另一数据集，并保留两种错误的分项结果与代价。

工作台项目 `project-0297c80ceb064449be91a696fe1e1e7e` 读取两套共 21,000 条测试记录，先检查二元预测数据，再按切分、分组和实际标签重计数。8 组、三模型共 48 个混淆矩阵单元全部与独立审计一致。工作台保存两套逐行预测、验证时选模和测试差异，保留跨数据集待验的问题。两次分析、一次来源读取，6 个请求经新进程重放保持原快照。注册及报告包校验未重新拟合。

最终报告位于 `runs/fairlearn-credit-loan-20261122/workbench/reports/b16f654748793beb087258b22294d6d8239b3f56a582b6e1ca4cfc2ca383484a/`。报告里的来源观察可展开到两次选择和实测指标，输入包保留完整原文件。

## 本地复跑

固定归档、安装日志、逐条预测和指标在 `runs/fairlearn-credit-loan-20261122/`。原始输出为 `original/`，异进程复跑为 `replay/`。用新输出目录运行上游实例。省略 `--example` 和 `--data` 时复算已有预测，无须训练。

~~~powershell
$r = 'runs/fairlearn-credit-loan-20261122'
$src = "$r/fairlearn-2fa7fec1eb2bb3b1adb34d8e41061a1940539533"
uv venv "$r/.venv" --python 3.12 --no-project
uv pip install --python "$r/.venv/Scripts/python.exe" $src numpy==2.2.6 scipy==1.16.3 scikit-learn==1.8.0 pandas==2.3.3 lightgbm==4.6.0 matplotlib==3.10.8 xlrd==2.0.2
& "$r/.venv/Scripts/python.exe" -B scripts/run_fairlearn_credit_example.py "$r/original-new" --example "$src/examples/plot_credit_loan_decisions.py" --data "$r/default of credit card clients.xls"
.venv/Scripts/python.exe -B scripts/run_fairlearn_credit_example.py "$r/original-new"
& "$r/.venv/Scripts/python.exe" -B scripts/run_fairlearn_credit_holdout.py "$r/default of credit card clients.xls" "$r/original-new" "$r/holdout-new"
& "$r/.venv/Scripts/python.exe" -B scripts/run_fairlearn_credit_holdout.py "$r/default of credit card clients.xls" "$r/original-new" "$r/holdout-seed-new" --split-seed 20261122
.venv/Scripts/python.exe -B scripts/register_fairlearn_workbench.py --first "$r/holdout-new" --second "$r/holdout-seed-new" --root "$r/workbench-new"
~~~
