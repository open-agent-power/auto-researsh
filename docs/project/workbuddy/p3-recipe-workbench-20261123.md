# P3 · 材料评分、原件接续与工作台对照

2026 年 11 月 23 日，新云电脑验证了两条材料路径。工作台把授权、条件选择、行动工件和待补问题记在原项目，按原请求核对时不增加用量。

## 评分反馈驱动下一步

原生 `materials.matbench-steels-published-score` 用固定 Matbench 输入和官方评分函数复算发布预测。五折 312 行的 20 个分数与发布值一致，五折算术平均 MAE 为 97.492873 MPa。首轮实际发现最大误差 1142.922329 MPa，对应 `mb-steels-101`。下一轮根据该结果请求匹配的原件。

| 同一项目内 | 实际动作 | 结果 |
| --- | --- | --- |
| 完整原档可用 | 一次评分、一次来源读取 | 原 Citrine 档 JSON `/542`，行 51047–51141，屈服强度 1233.3 MPa，记录条件 816 °C。温度所属工序或检测阶段待证。 |
| 原档被留出 | 一次评分、零来源读取 | 保留原评分，停在 `MISSING_EVIDENCE`，列出 `mb-steels-101` 和所需原档身份。 |

两条分别有项目与请求 ID，跨进程重放保持原评分、来源工件、快照与用量。支持完整 2,257,819 字节的 Citrine v3 原档和已经核对字节的精确摘录，报告区分两种来源身份。 [原生评分入口、原件和复跑](w04-matbench-steels-20261122.md#项目原生评分接续)

## 同输入的工作台对照

使用同一份 312 行发布预测误差和 Citrine 可追溯性数据，提问 `mb-steels-058` 的原档能支持什么温度字段。两臂先运行相同表格审计，具备同一资料包、三种候选工具、各最多两次行动。原档有 156 条无精确匹配、152 条唯一、4 条多重匹配。这个案例用于验证已知样本的工作台接入。

| 路线 | 第二步 | 工具 / 读证 | 最终可核对的依据 |
| --- | --- | --- | --- |
| 固定流程 | 按 Fold 做分组画像 | 2 / 0 | 保存分组核对，未读取试验记录。 |
| 按证据接续 | 读同一授权下的两处原记录 | 1 / 1 | Citrine v3 JSON `/248` 与 `/257` 均记录 1038 °C。保留试样身份和温度阶段未决。 |
| 留出原件 | 等待有授权的精确原件 | 1 / 0 | 保存审计、缺件原因和原件身份。 |

两个出处对应原档 25162–25268、26125–26231 行，原文摘录按字节校验。固定与接续两臂只在后续选择不同。一次来源读取可包含两个定位。本次模型调用和新增付费调用均为零。 [固定 Matbench 原档及来源限制](w04-matbench-steels-20261122.md#两条漏标的原档追溯)

浏览器的 1440×900 和 390×844 实测验证了两臂排版、四个原工件读取、缺件展示和刷新后只读恢复。独立检查覆盖了规则源码变更、中断后确认已结算用量、原件选区身份和不同预算不得配对。

## 复跑入口

先按 [Matbench 原生评分说明](w04-matbench-steels-20261122.md#从干净克隆复跑原生两轮) 准备固定原档与评分运行环境。工作台对照使用 [配对脚本](../../../scripts/run_matbench_recipe_pair.py)，`prepare` 保存问题、数据及授权，`run` 在有界本机工作台运行，`replay` 对另一个进程的同一管理目录核对原请求。各阶段使用同一 `--output`，端口以启动服务为准。

```bash
python -B scripts/run_matbench_recipe_pair.py prepare \
  --benchmark src/autoresearch/data/matbench_steels.json.gz \
  --folds "$assets/folds.json" --published "$assets/results.json.gz" \
  --companion "$assets/steel_strength.json.gz" --original "$assets/steeldata_final-autopif_new.json" \
  --output runs/matbench-recipe-pair
python -B scripts/serve_local_workbench.py --root runs/matbench-recipe-workbench --port 18796 --enable-local-actions
```

从另一个终端运行 `python -B scripts/run_matbench_recipe_pair.py run --output runs/matbench-recipe-pair --port 18796`。重启上述服务后，将 `run` 改为 `replay`。在研究页的“配方运行与对照”打开任一正例项目即可查看配对。原生评分和对照保留在新云 `runs/continuous-20261123/`。

材料的 AgentArts 中国站实际运行、远端实时 OKS 查询及平台原生回执自动回流仍需可用的平台会话和实际运行回执。 [已发生的 GovInfo AgentArts 运行](govinfo-education-demo-20261122.md)
