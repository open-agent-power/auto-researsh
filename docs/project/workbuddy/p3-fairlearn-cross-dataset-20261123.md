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
