# Matbench 资料库到原件的两步本机探针

本机 OKS 0.6.23 从核准的 Matbench 钢材入口取回原件索引卡和两个原生配方。探针提交问题、入口和一次额度，先运行 Workbench 原生评分，再自动调用现有定位和补原件入口。同一项目、同一授权实际执行了一次评分和一次来源读取。这份历史探针以原生 `research-start` 和 `research-start-supply` 两个关联批次运行。当前工作台的目录入口把这两步放进一个原生批次。 [原生 Matbench 评测](w04-matbench-steels-20261122.md) · [GovInfo 资料库桥](p3-oks-native-library-20261123.md)

## 真实回执

| 阶段 | 实测次数 | 结果 | 实测秒数 |
| --- | --- | --- | --- |
| OKS 检索及资产核验 | 1 | 取回 `matbench-steels-published-score`、`cited-document-source-review` 和原件索引卡 | 0.977 |
| Workbench 评分 | 1 | 核验 312 行与 20 项发布分数。实际最大绝对误差为 1142.922 MPa，样本 `mb-steels-101` | 2.618 |
| Workbench 只读定位 | 1 | 以本项目已完成的评分原件为输入，从完整原档和成分表精确定位 JSON `/542`、原档行 51047–51141。查前查后快照一致 | 0.077 |
| 补原件及来源动作 | 1 | 读取完整原档中的该区间。保存屈服强度 1233.3 MPa、`Temperature` 816 °C、试样身份与温度阶段待证 | 1.989 |

评分前的 `approved-before-score.json` 只含数据集、资料包、完整原档、成分表和配方卡身份。`pre-score-request.json` 显示 `evidence: null`、获准的原件 SHA-256 及原额度。样本号由实际评分产出。原档行号和 JSON 指针首次出现在评分完成后的定位回执。最终账本为评分 1/1、来源读取 1/1、重拟合 0、模型与付费调用 0。上述秒数来自一次有进程跟踪的本机运行。

三个独立控制均停在受理前。错数据集用 0 次 OKS；缺原件索引卡与替换成分表首字节各经过一次真实召回。进程跟踪合计 3 次 recall。回环 IPv4、IPv6 和本机 NSS 探测是本次仅见的网络地址。重新启用同一个项目根目录后，评分和补原件的原请求都重放出原结果，平台未启动 OKS，新增定位、评分和来源动作均为 0。

| 冻结资产 | 原始长度 | SHA-256 |
| --- | ---: | --- |
| Matbench 原生评分包 | 4,911,635 | `f0f6e3566d5d65acc7ebf5058b9721ac57ba496e46c5a37fc602bc7dbe039a64` |
| Citrine 完整 v3 原档 | 2,257,819 | `32603701bf9291cd525deee61e789a1c653c0932927dcec044c2947968cde7c5` |
| steel_strength 成分表 | 14,945 | `e36501d7057cd833223bb8ed9948668b5ac90fd585d29a749f45af51c1d7f6ad` |

原始样本记录依据固定成分和已知实测屈服强度回溯。此方法用的是事后标签。温度阶段和试样身份仍需独立资料。 [Citrine 原件](https://citrination.com/datasets/153092/version/3/file/548651) · [成分表](https://ndownloader.figshare.com/files/13354691)

## 单批次生产入口

`MatbenchLibraryEntry` 声明封存评分包、完整原档、成分表与原件索引卡，各自带主机相对路径和摘要，另带两张审核配方卡。工作台在原生受理目录下保存前述冻结资产和摘要，用户请求保留问句、入口 ID 与原授权。原计划只绑定 `knowledge_scope.source_sha256`，不存在预设选择。核准文件和 OKS URI 逐项比较，前端不用提供路径或列表。沿用 GovInfo 目录已有的本机检索边界，每通道最多 4 条。

首轮评分写入已完成回执、动作身份和其产物后，唯一候选的定位回执绑定项目快照、首轮动作与产物摘要、原档及成分表摘要、选择范围、待件和定位结果摘要。随后复用现有原件注册和来源读取，权限核对从原额度取得。保留原 `batch.body` 的摘要，派生选择单独保存。恢复时读取已封存输入及派生选择，并保持原动作和请求 ID。多重匹配、无匹配或身份不一致进入待证分支。 [现有定位器](../../../src/autoresearch/matbench_original_locator.py) · [原件入口](../../../src/autoresearch/workbench_research_supply.py)

### 在主机准备目录

使用固定 Matbench Python 环境和本机 OKS 0.6.23。资料目录须有固定版本的 `folds.json`、`results.json.gz`、`steel_strength.json.gz` 和 `steeldata_final-autopif_new.json`。`--output` 指向新的本机目录。命令核对四个输入、记录 OKS 启动器 SHA-256，再用生产解析器真实召回原件索引和两条不同的配方卡。预检通过后公布 `catalog.json` 和相对路径资产。原档保留在主机目录。

```bash
"$MATBENCH_PY" -B scripts/run_oks_matbench_library.py provision \
  --inputs "$ASSETS" --oks "$OKS_EXE" --output "$LIBRARY"
"$MATBENCH_PY" -B scripts/serve_local_workbench.py --root "$MANAGER" --enable-local-actions \
  --research-catalog "$LIBRARY/catalog.json" --oks-executable "$OKS_EXE"
```

如需在同一个工作台提供 GovInfo 入口，在 `provision` 命令追加 `--with-govinfo-xml "$CFR17_XML"`。用此前固定的 2025 年度 Title 17 Volume 1 XML。命令在同一暂存目录用同一个 OKS 实际核验两个入口和各自的错范围对照，两项通过后发布同一份 `catalog.json`。工作台随后可选择 `govinfo-title17-19-01` 或钢材入口。 [GovInfo 固定原档与摘要](p3-oks-approved-source-entry-20261123.md)

工作台选择 `Matbench steels · Citrine v3`，询问最大留出误差对应的 Citrine 原件，给一次评分和一次来源读取的授权。资料入口 ID 是 `matbench-steels-published-citrine-v3`。命令的 `prepare` 和 `prepare-native` 仍可调用同一生产准备流程。 [工作台资料库入口](../../local-workbench.md#从核准的本机-oks-资料库启动)

## 复跑历史两阶段探针

`run` 和 `replay` 用于复现本页保留的独立开始和补原件控制。新探针使用同一个生产 OKS 解析器，既有探针仍使用保存的原回执重放。

用已准备好的固定 Matbench Python 环境、完整本机资料和已安装的 OKS 运行。`--inputs` 指向有 `folds.json`、`results.json.gz`、`steel_strength.json.gz` 与 `steeldata_final-autopif_new.json` 的目录。

```bash
"$MATBENCH_PY" -B scripts/run_oks_matbench_library.py run --inputs "$ASSETS" --oks "$OKS_EXE" --output "$RUN"
"$MATBENCH_PY" -B scripts/run_oks_matbench_library.py replay --output "$RUN"
```

当前实际结果保存在隔离工作树的 `runs/oks-matbench-probe/run/`。`verification.json` 的 SHA-256 为 `acd96f82d2829aad3436f272f7106245feba7a418b559e7f44e2d3773d99befe`。目录同时保留评分工件、来源工件、选区之前的固定资产和选区之后的真实回执。 [探针脚本](../../../scripts/run_oks_matbench_library.py)
