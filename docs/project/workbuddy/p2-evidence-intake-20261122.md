# P2 · 首批配方实际回执验收

11 月 22 日逐项查看已有原回执，按拟采用的工作流核版本与最小例。十张候选均有固定来源和实际调用记录，六张完成其范围内的最小例，四张有部分执行证据。相同输入的直跑和项目内实际调用目前核到 OR-Tools、M4 两张。BEIR 有项目内替代检索，其他配方的工作台步骤主要是审核、来源读取和接续。 [现行清单](recipe-manifest-20261122.json) · [阶段验收要求](continuous-plan.md#阶段交付)

| 配方 | 已完成的实际操作 | 仍差的验收 |
| --- | --- | --- |
| Matbench | 发布预测重算官方五折，覆盖和补证已进工作台 | 原 AMMExpress 单折训练和搜索 |
| Fairlearn | 原例跑通，两次留出验证并复核分组指标 | 原生项目发起干预请求及原 ID 恢复 |
| NumPy ASV | 两版本双顺序实测，原计时进入工作台 | 从项目调用并保存原基准对照 |
| BEIR SciFact | 项目内替代检索、错例审计及原评分器 | 原 Elasticsearch 后端，隔离启动先前被执行环境策略拒绝 |
| OR-Tools | 官方样例、FT06 和 LA01，以及同输入项目派发 | 真实设备观测仍待另案 |
| OpenML CC18 | 两条原 Weka 配置按十折分别重训，逐行对照并接回工作台 | 项目内直接派发 Weka 训练 |
| GPT Researcher | 固定版本本地资料生成与真实缺件接续 | 项目内原报告生成与第二个独立问题 |
| data-to-paper | 原手稿、早版两项回归、B1 交叉表和原生分组接续 | 整篇研究的原工作流重跑与回执恢复 |
| Agent Laboratory | 原计划阶段实跑，保留错误建议及有出处、缺出处分支 | 完整原 YAML 流程及阶段恢复 |
| M4 Hourly | 原评分器直接执行、同输入项目执行和原 ID 重放 | 原数据和预测的再分发条款待核 |

现行门禁只剩 `R7_min_example`，对应四个最小例未完整复跑。11 月 20 日清单仍得到当时的 `R5/R6/R7` 未通过。门禁机械检查清单结构和文件存在，表中范围依据原回执查看得出。门禁自检 16 项均通过，新增用例核实「有调用记录的部分实跑」仍会留在待验。

~~~powershell
.venv/Scripts/python.exe -B scripts/p2_recipe_check.py --manifest docs/project/workbuddy/recipe-manifest-20261122.json --out runs/p2-gate-20261122
~~~

本次 OpenML 新复现使用原 OpenML flow 和 Weka 发布档。 [复跑命令、逐条结果和工作台回执](w04-openml-chess-20261122.md)
