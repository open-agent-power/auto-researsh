# W04 · OpenML 棋类任务两条公开运行复现

固定 OpenML-CC18 study 99、task 3、数据 `kr-vs-kp` v1 及官方十折。运行 28 为 LogitBoost + DecisionStump，运行 78 为 NaiveBayes。公开 flow 给出 Weka 3.7.10 及分类器修订 9186、9785。使用 Weka 项目发布的 monolithic JAR，本机实际读取的版本和两项修订均吻合。Maven 同号包内的运行时版本读到 `3.7.11-SNAPSHOT`，最终复现使用正式发布档。训练用本机 JDK 21.0.11，每折按原清单顺序取训练行，传给模型的测试实例遮去真值。 [OpenML 任务](https://www.openml.org/t/3) · [运行 28](https://www.openml.org/r/28) · [运行 78](https://www.openml.org/r/78) · [Weka 发布档](https://sourceforge.net/projects/weka/files/weka-3-7/3.7.10/)

| 原运行 | 新训练后正确数 | 标签逐条差异 | 概率最大绝对差 |
| --- | ---: | ---: | ---: |
| 28 LogitBoost | 2,999 / 3,196 | 0 | 4.99318 × 10⁻⁷ |
| 78 NaiveBayes | 2,794 / 3,196 | 0 | 4.99872 × 10⁻⁷ |

原发布概率保留六位小数。两次正式运行各拟合 20 个模型，逐条预测、版本日志和审计 JSON 字节一致。全过程本地复跑，未发布运行。两种算法仍有 413 条预测不同，93 条均错。结果限于该公开任务和记录中的两种配置。

工作台项目 `project-5877f283ef7047a287b1fa74b7259588` 以新训练的预测为输入，原生审计和按折分组核对 3,196 条及全部十折。再用来源读取保留两份原始预测、运行时日志、复算摘要和待核分歧。两次进程接续重放保持快照。报告包四文件逐项验过，位于 `runs/openml-cc18-chess-20261122/weka-retrained-v1/workbench/reports/2fdbf8ab0bdfed4432db90eb9c7f3931ca276f79e598ae60099b14ac6a7ed3a2/`。Java 训练入口在工作台外执行，工作台原生执行的是预测复核与取证接续。

~~~powershell
$r = 'runs/openml-cc18-chess-20261122'
$out = "$r/weka-retrained-new"
.venv/Scripts/python.exe -B scripts/retrain_openml_chess.py --bundle $r --jar "$r/weka-3-7-10-monolithic.jar" --output $out
.venv/Scripts/python.exe -B scripts/run_openml_chess_workbench.py --bundle $r --retrained $out --workspace "$out/workbench"
~~~

`$r` 保留 OpenML 原任务、数据、划分、公开预测、运行和 flow 元数据。Weka 库和数据原件留在本机运行目录。 [上游基准用法](https://docs.openml.org/benchmark)
