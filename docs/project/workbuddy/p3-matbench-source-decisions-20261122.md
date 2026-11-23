# P3 · Matbench 来源核对与下一步决策

问题是能否从原始记录提取有依据的 `Temperature`，并在多个原始记录或找不到原始记录时决定下一项。原档没有定义温度属于哪个阶段。原始条件可引用，热处理或试验阶段继续待证。已知的 `mb-steels-101`、`mb-steels-108` 只用于前期接线。 [原始数据和匹配方法](w04-matbench-steels-20261122.md#两条漏标的原档追溯)

## 事前冻结

用 312 条官方 Matbench 数据以及已固定的 matminer、Citrine v3 原档，取 6 条唯一匹配、6 条零匹配、全部 4 条多重匹配。各组按带固定前缀的样本 ID 摘要排序，排除两条接线样本。模型前保存题目、首轮结果、题标、动作及计数口径。题标另存。样本组用于覆盖三种决策情形，比例取决于本次分层设计。

本地 OKS 0.6.23 原生召回了原档说明、同源补档及在项目中已有的 `cited-document-source-review` 配方。默认四条 episodic 命中被初始化画像占满，改为八条后原档说明在第七条，配方为知识结果首条。两个主要流程用相同原件、首条观察与每案最多两个来源动作。先从原档索引取得定位，唯一记录会带温度摘录，多重匹配交回原件索引供第二次核对。一次批查可直接取回所有必要条件，另作为本机固定基线。表中的读取是每条样本的逻辑源动作，源码会将固定原档载入内存复用。

## 首轮实际对照

| 流程 | 完整正确 | 逻辑来源动作 | 模型调用 |
| --- | ---: | ---: | ---: |
| 固定，有记录就继续复核 | 16 / 16 | 26 | 0 |
| 固定，本地直接批查条件 | 16 / 16 | 16 | 0 |
| 按证据的规则接续 | 16 / 16 | 20 | 0 |
| 本机 Qwen3 原选择 | 7 / 16 | 16 | 16 |

规则在 6 条唯一匹配用已有摘录，6 条零匹配保持等待，4 条多重匹配读全体候选。后者均能核到共同温度，分别为 1038、900、885、816 °C。共同条件引用两个原档位置，试样身份仍有歧义。规则比固定复核少六次读取，批查完整原档更省。

模型使用库中固定的 `qwen3:4b` 摘要，实际输入 4,815、输出 168 Tokens。15 次选报告，1 次等待。5 条缺源和 4 条多重匹配请求直接报告，执行端均拒绝生成报值，9 条保留未解决。换进程按原请求重放，结果一致，零新增推理。

## 原样本诊断

首轮结束后另存一份诊断。没有原档候选时，宿主直接等待。唯一匹配给模型 `REPORT` / `WAIT`，多重匹配给 `VERIFY_ALL` / `WAIT`。同批样本得到 12 / 16，含 6 条宿主等待和 6 条模型报告。模型在 4 条多重匹配全部选等待。10 次本机调用实际输入 3,157、输出 104 Tokens。这个诊断复用同一批题，证明限制选项仍不能让该模型主动复查歧义。下一轮保留确定的资料核对动作，再让 Agent 根据实际核对结果决定如何陈述或补证。

## 接续与复跑

工作台项目 `project-4a863c7b4fd6402d9be716dc1d29ecd3` 保存 16 条实测、原模型请求及答复。原始 842 条 Citrine 文件按原字节登记，原生配方读出了唯一案例及多重案例中三个出处的行号。第二次证据读取保存决策失败与待补问题。两个进程七项原请求均重放到 `1651af1aa2a32f6ee9fee8563b7ccaac67763594afce7bd0d87628118134640b`。报告四工件按原清单核验，路径 `runs/p3-matbench-source-20261122/workbench/reports/cfea9f9cbcb042c8f0f334704c2899117220eb5526d8e5f63286f354ecbf7e27/`。这批决策用本机适配器运行，原结果随后进入工作台，材料课题的 AgentArts 运行待验。

## AgentArts 节点本机预检

用原档两例和实际 OKS 命中生成三份代码节点、两套公开输入和两段提示。`mb-steels-058` 读取原档 `/248`、`/257` 后核到共同温度 1038 °C，报告同时保留试样身份及温度阶段待证。`mb-steels-139` 第一轮零匹配，第二轮等待，无追加读取。验证拦下了缺源强读、遗漏半数原件的共同条件引用，以及第二轮绑定错误观察编号。两次生成的八份文件逐字节一致。本机预检用固定选择调用了实际节点代码。中国站套餐用量页提示登录超时，材料草稿未试跑。

~~~powershell
$r = 'runs/p3-matbench-source-20261122'
$s = 'runs/matbench-steels-official-20261122/source-followup'
.venv/Scripts/python.exe -B scripts/run_matbench_source_decisions.py live --root $r --source $s
.venv/Scripts/python.exe -B scripts/run_matbench_source_decisions.py live-eligible --root $r --source $s
.venv/Scripts/python.exe -B scripts/register_matbench_source_decisions.py --run $r --original "$s/steeldata_final-autopif_new.json" --root "$r/workbench"
.venv/Scripts/python.exe -B agentarts/build_matbench_source.py --run $r --original "$s/steeldata_final-autopif_new.json" --out "$r/agentarts-preflight-new"
~~~
