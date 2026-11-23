# W04 · Matbench steels 官方五折复算

Matbench 源固定在 `2d69448adcdad77c074ffb87619e17ac14366f39`。AMMExpress v2020 发布档含逐折原预测，来自 Matbench 0.1.0 的原始实验。这次用同一仓库当前固定提交的评分模块复算，程序仅在本机读取原件。项目保留的 312 条原始钢材样本与官方数据元数据哈希一致，数据为 CC BY 4.0，来源为 Citrine Informatics 的钢材机械性能记录。 [发布原件](https://github.com/materialsproject/matbench/blob/2d69448adcdad77c074ffb87619e17ac14366f39/benchmarks/matbench_v0.1_automatminer_expressv2020/results.json.gz) · [官方折](https://github.com/materialsproject/matbench/blob/2d69448adcdad77c074ffb87619e17ac14366f39/matbench/matbench_v0.1_validation.json) · [数据及署名](../../../src/autoresearch/data/README.md)

运行环境为独立 Python 3.12。从固定源构建 Matbench 0.6，使用 matminer 0.9.3、scikit-learn 1.8.0、NumPy 2.2.6。PyPI 同号包要求 scikit-learn 1.0.1，和本轮 Python 环境的既定版本冲突，最终使用固定 GitHub 提交里的完整包源码。评分模块文件摘要与固定源一致。 [官方评分模块](https://github.com/materialsproject/matbench/blob/2d69448adcdad77c074ffb87619e17ac14366f39/matbench/data_ops.py)

## 发布结果复算

按官方使用的 mb-steels ID 对齐原值和逐条预测。五折的测试行互不重复，合计覆盖全部 312 条，每折的训练加测试覆盖同一原数据。用 Matbench 评分器及独立公式分别计算 MAE、RMSE、MAPE 和最大误差，逐折 20 个值均与原发分数一致。

| 统计量 | 五折算术平均 | 五折标准差 |
| --- | ---: | ---: |
| MAE / MPa | 97.492873 | 13.791923 |
| RMSE / MPa | 154.016055 | 40.953110 |
| MAPE | 0.069643 | 0.011196 |
| 各折最大绝对误差 / MPa | 708.020457 | 331.660714 |

全数据最大绝对误差为 1,142.922 MPa，对应第 4 折的 `mb-steels-101`。两次独立复算的原预测 CSV 和评分 JSON 逐字节一致。此回执覆盖已发布预测的评分，原 AMMExpress 特征流水线及搜索训练待原环境和相应算力。ICT 原有的成分分组选留项目另有自己的数据划分。 [官方排行榜](https://matbench.materialsproject.org/Leaderboards%20Per-Task/matbench_v0.1_matbench_steels)

## ICT 同折覆盖诊断

复用项目已有的 14 元素原子分数解析。每折用五个近邻拟合成分基线。训练行各自到其他训练行的最近距离取 80% 分位作为覆盖阈值，测试行到训练集的最近距离超过阈值时做标记。全程未使用该折测试目标来定阈值。实际用原评分器核 5 近邻五折平均 MAE 为 100.563771 MPa，原发布 AMMExpress 为 97.492873 MPa。

| 逐条预测 | 标记组 MAE（64 条） | 其余组 MAE（248 条） | 标中的 31 个最大误差 |
| --- | ---: | ---: | ---: |
| 已发布 AMMExpress | 141.36 MPa | 86.15 MPa | 15 |
| 本机 5 近邻 | 134.65 MPa | 91.81 MPa | 11 |

对 AMMExpress，21% 左右的样本被标记，命中约 48% 的最大误差。仍漏掉 16 条，包括原预测误差最大的 `mb-steels-101` 和 `mb-steels-108`。标记可用于安排复核优先级。基准资料只含成分及屈服强度，两个漏标样本的原档补证见下节。两次独立诊断的设计、逐行距离、分组与指标完全一致。

工作台项目 `project-df49ae93a3544a35b55544f54102b175` 已核 312 条，运行原生分组计数并重新读取原件，保留漏标待补证。六个原请求在另一个进程重放保持同一快照。报告包在 `runs/matbench-steels-official-20261122/workbench/reports/73f0373cd7bd17dfea57845a5f19c5d37ffcaac5329fc319d7c4692b0dc1faae/`。

## 两条漏标的原档追溯

已取得 Citrine 153092 第 3 版 `steeldata_final-autopif_new.json`，含 842 条记录。用 matminer 的 `steel_strength` 从 Matbench 的配方与实测屈服强度唯一回连 312 条，再按 13 个元素的重量百分比和实测屈服强度精确比对 Citrine。此核对使用已知屈服强度，适用于事后追溯。 [Citrine 数据目录](https://citrination.com/datasets/153092/show_files/) · [原始文件](https://citrination.com/datasets/153092/version/3/file/548651) · [matminer 数据说明](https://hackingmaterials.lbl.gov/matminer/dataset_summary.html#steel-strength)

| 样本 | 原档 JSON 下标（从 0 起） | 屈服强度 | 原档条件 |
| --- | ---: | ---: | --- |
| `mb-steels-101` | 542 | 1,233.3 MPa | `Temperature` 816 °C |
| `mb-steels-108` | 83 | 2,356.4 MPa | `Temperature` 816 °C |

两例在原档均唯一。该字段附在屈服强度记录上，原档未注明温度对应的工序或测试阶段。工序与失效机制继续待证。对 312 条全量比对，152 条唯一、4 条各有两条匹配、156 条无精确匹配。待验任务把两例用作开发案例，下一批在预先冻结的样本上检验唯一匹配、歧义和缺件时的后续决定。公开原件与两份字节一致的报告位于 `runs/matbench-steels-official-20261122/source-followup/`。

## 复跑

原版评分数据位于 `runs/matbench-steels-official-20261122/score/` 及 `score-replay/`，覆盖诊断为 `support/` 和 `support-replay/`。

~~~powershell
$r = 'runs/matbench-steels-official-20261122'
& "$r/.venv/Scripts/python.exe" -B scripts/run_matbench_steels_official.py --data src/autoresearch/data/matbench_steels.json.gz --folds "$r/folds.json" --published "$r/results.json.gz" --output "$r/score-new"
& "$r/.venv/Scripts/python.exe" -B scripts/run_matbench_steels_support.py --data src/autoresearch/data/matbench_steels.json.gz --folds "$r/folds.json" --published "$r/results.json.gz" --output "$r/support-new"
.venv/Scripts/python.exe -B scripts/register_matbench_steels_workbench.py --score "$r/score-new" --support "$r/support-new" --root "$r/workbench-new"
$source = "$r/source-followup"
.venv/Scripts/python.exe -B scripts/check_matbench_steels_citrine.py --benchmark src/autoresearch/data/matbench_steels.json.gz --companion "$source/steel_strength.json.gz" --original "$source/steeldata_final-autopif_new.json" --row mb-steels-101 --row mb-steels-108 --output "$source/source-trace-new.json"
~~~

## 项目原生评分接续

`materials.matbench-steels-published-score` 从项目控制器调用同一份固定官方评分器。固定资料目录包含 `folds.json` 和 `results.json.gz`。接入时先核对两份原件的摘要，再保存发布预测归档和钢材五折。全任务折文件留在上游资料目录，原始摘要与提取后的钢材五折摘要均进入项目。

```bash
python -B scripts/run_research_project.py prepare-source \
  --method materials.matbench-steels-published-score \
  --input "$matbench_inputs" --output "$matbench_packet"
python -B scripts/run_research_project.py create \
  --workspace "$matbench_project" --method materials.matbench-steels-published-score \
  --source "$matbench_packet" --goal '复算公开预测并核原始试验记录' \
  --budget-ref local:matbench-published-score --max-tool-calls 1
python -B scripts/run_research_project.py advance-recipe \
  --workspace "$matbench_project" --request-id matbench-published-score \
  --recipe examples/research-recipes/matbench-steels-published-score.json --expected-state-version 0
```

也可用 `LocalWorkbench.import_project` 导入未运行的项目，再提交两轮配方。首轮保存所有 312 条原预测与误差。第二轮的缺件要求引用首轮计算出的最大误差样本 ID。提供相应原件和精确选区时读取原档。评分、原文抽取、样本对应与温度阶段分别由各自原件支撑。保持原请求 ID、原配方与原状态版本可复查已有结果和工具用量。

### 从干净克隆复跑原生两轮

在 Linux 和 Python 3.12 环境中，从产品根执行。下面的固定上游目录提供评分器源码、完整评价折和发布预测。Citrine 原档和成分表的文件摘要由准备命令核对。

```bash
r=runs/matbench-native-20261123
mkdir -p "$r/inputs"
git clone --no-checkout --filter=blob:none https://github.com/materialsproject/matbench.git "$r/upstream"
git -C "$r/upstream" checkout --detach 2d69448adcdad77c074ffb87619e17ac14366f39
cp "$r/upstream/matbench/matbench_v0.1_validation.json" "$r/inputs/folds.json"
cp "$r/upstream/benchmarks/matbench_v0.1_automatminer_expressv2020/results.json.gz" "$r/inputs/results.json.gz"
curl -fSL 'https://ndownloader.figshare.com/files/13354691' -o "$r/inputs/steel_strength.json.gz"
curl -fSL 'https://citrination.com/datasets/153092/version/3/file/548651' -o "$r/inputs/steeldata_final-autopif_new.json"
uv venv --no-project --python 3.12 "$r/.venv"
uv pip install --python "$r/.venv/bin/python" \
  numpy==2.2.6 scipy==1.18.1 scikit-learn==1.8.0 pandas==2.3.3 \
  matminer==0.9.3 monty==2026.10.21 pymatgen==2026.10.24 \
  h5py==3.16.0 reportlab==4.4.9 matplotlib==3.10.8 pypdf==6.21.4
uv pip install --python "$r/.venv/bin/python" --no-deps -e "$r/upstream"
"$r/.venv/bin/python" -B scripts/run_matbench_native_source.py prepare \
  --inputs "$r/inputs" --companion "$r/inputs/steel_strength.json.gz" \
  --original "$r/inputs/steeldata_final-autopif_new.json" --output "$r/native" --source-mode archive
"$r/.venv/bin/python" -B scripts/run_matbench_native_source.py run --output "$r/native"
"$r/.venv/bin/python" -B scripts/run_matbench_native_source.py replay --output "$r/native"
```

`run` 和 `replay` 各启动普通回环工作台 HTTP 服务，也可通过 `--port` 指定本机端口。`archive` 固定完整公开原档及原行号，`excerpt` 固定同一条记录的逐字选段、原档摘要和选段摘要。证据只留本机工作区。`native/verification.json`、`verification-replay.json` 保存不同进程的项目、请求、额度和原产物摘要，`native/report.json` 保存报告清单。用同一 Python 启动 `scripts/serve_local_workbench.py --root "$r/native/workbench"` 可浏览两个项目。

完整原档实测共 2,257,819 字节。首轮复算 312 条、20 个发布分数，平均 MAE 97.492873 MPa。最大误差样本 `mb-steels-101` 为 1,142.922 MPa。第二轮核对 Citrine 原档 `/542` 的第 51047–51141 行，记录列出屈服强度 1233.3 MPa 和 `Temperature` 816 °C，温度所属环节仍待原始流程说明。有原件的项目使用一次评分、一次来源读取。抽掉原件的项目只评分一次，指出 `mb-steels-101` 所需证据后等待。两个原请求在新进程按原身份恢复，工件和用量一致。
