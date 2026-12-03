# P2 · 十条已验最小例

2026 年 11 月 23 日，按持续计划的替代来源条款纳入 Statsmodels Longley 和 SciPy Fisher exact。现行入库清单覆盖资料研究、数据评测和工程计算，每条均有固定版本、已执行的最小例和项目调用记录。 [现行清单](recipe-admitted-20261123.json) · [阶段验收](continuous-plan.md#阶段交付)

| 序号 | 配方 | 原入口与项目回执 |
| --- | --- | --- |
| 1 | Matbench 钢材 | 原 AMMExpress 在官方折完成有界训练。原生项目执行五折评分，再读出处。 [原训练](w04-matbench-ammexpress-fit-20261123.md) · [项目](p3-recipe-workbench-20261123.md) |
| 2 | Fairlearn Credit Loan | 原例训练评估、留出切分和独立 HMDA 实跑，工作台复算分组混淆结果。 [原例](w04-fairlearn-credit-loan-20261122.md) · [独立数据](p3-fairlearn-cross-dataset-20261123.md) |
| 3 | NumPy ASV | 双版本双顺序实测，原计时和来源回执进入工作台。 [回执](w04-numpy-asv-20261122.md) |
| 4 | BEIR SciFact | 原 Elasticsearch 和原评分器复跑，工作台运行同输入的本地变体。 [回执](w04-beir-scifact-official-20261123.md) |
| 5 | OR-Tools Job Shop | 原样例求解和独立工程基准，工作台按资源变动重排。 [回执](w04-ortools-jobshop-20261122.md) |
| 6 | OpenML-CC18 | Weka 两条原配置各按官方十折重训，工作台复核分歧与共同错例。 [回执](w04-openml-chess-20261122.md) |
| 7 | GPT Researcher | 本机原版运行两臂，保存同段适用条件错例和工作台取证。 [回执](w04-gpt-researcher-local-20261122.md) |
| 8 | Statsmodels Longley OLS | NIST 23 项校准通过，标准化后复核预测一致性。工作台原生核对共同趋势并回读 NIST。 [回执](w04-statsmodels-longley-20261123.md) |
| 9 | SciPy Fisher exact TeaTasting | 原 SciPy、R 和整数枚举核对尾概率，工作台追查两种优势比定义。 [回执](w04-scipy-fisher-tea-20261123.md) |
| 10 | M4 Hourly | 两组公开预测的官方指标直跑与原生项目复算一致。 [回执](local-loop-20261122.md#m4-官方评分进入项目控制器) |

原候选 `data-to-paper social_network` 保留三段历史回放，整篇生成缺原文献交互和写作记录。`Agent Laboratory` 保留原解析、500 题评分和计划复跑，完整原 YAML 的阶段记录仍缺。两张原卡和原清单继续保留。 [原候选清单](recipe-manifest-20261122.json) · [B1 回放](w04-data-to-paper-b1-replay-20261123.md) · [Agent Laboratory 实测](w04-agent-laboratory-math500-preflight-20261123.md)

在留有原回执的云工作区运行清单门禁。干净克隆需按各配方卡复跑或接续实际回执。原项目和新配方的调用范围见清单中的 `product_call_scope` 和卡片说明。

```bash
python scripts/p2_recipe_check.py \
  --manifest docs/project/workbuddy/recipe-admitted-20261123.json \
  --out runs/p2-gate-admitted-20261123
```
