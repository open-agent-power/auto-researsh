# 评委 2 分钟上手

安装依赖并启动后，从同一个总览页试两道题。公开题会自己选表，合成私表题会用观察到的批次名选择原记录。随后可以查看真正跑过的固定对照、材料复算和公平性复算。

## 从干净检出启动

在 Linux 或 macOS 的终端执行。首次安装时间取决于网络。仓库已经包含工作台的浏览器资源。以下操作在运行代码基线 `5422b9e` 实测。

```bash
git clone https://github.com/open-agent-power/auto-research-agentarts.git
cd auto-research-agentarts
python3 -m venv .venv
.venv/bin/python -m pip install '.[sources,reports]'
.venv/bin/python -m pip install 'git+https://github.com/open-agent-power/open-knowledge-studio.git@300f507b6e5594f1a2d30d1307f23a249dca0d35#subdirectory=cli'
.venv/bin/autoresearch-workbench --root runs/judge-workbench --enable-local-actions \
  --starter-library --oks-executable .venv/bin/oks
```

打开 [项目总览](http://127.0.0.1:18791/#/overview)，找到「从问题和资料开始研究」。另一个终端可用 `curl -fsS http://127.0.0.1:18791/api/local-workbench` 查看已开放能力。首次启动只准备核准的本机目录与配方。点击「授权并开始研究」才执行操作。工作台使用本机目录和本机 OKS，模型默认关闭。

## 总览上先试这两条

1. **公开题。** 在「资料入口」选「按课题摄取 UCI 公开数据」，输入 `How strong is the linear association between Glazing Area and Cooling Load in a public dataset?`。点「资料核查」，把「公开取件上限」从 0 改为 3，再点「授权并开始研究」。工作台自行选择 Pearson 配方。可随同一提交附一份私密文本方法说明，由本机 OKS 查相关段落。已实测从能源目录的 11 个候选中选中 Energy Efficiency，读取出版说明和官方 CSV，得到 768 对样本和 Pearson r ≈ 0.207505。冷跑实耗 3 次官方 HTTPS GET、2 次本机工具、1 次原件读取。已缓存时可将取件上限设为 0。 [实际报告](project/workbuddy/evidence/uci-energy-efficiency-research-report.pdf) · [来源与回执](project/workbuddy/research-loop-20261124.md#用题目发现公开数据并运行实验)
2. **私表题。** 在同一总览选「上传项目私密 CSV」，选择 [inspection.csv](../examples/judge-private-inspection/inspection.csv)，在「项目私密资料（可选）」同时附上 [protocol.md](../examples/judge-private-inspection/protocol.md)、[instrument-north.md](../examples/judge-private-inspection/instrument-north.md) 和 [instrument-south.md](../examples/judge-private-inspection/instrument-south.md)。这些都是虚构数据。输入 `If the zero rate of defects exceeds the threshold in the attached protocol, find the lot with the most zeros and read its instrument record.` 然后点「资料核查」和「授权并开始研究」。「资料核查」在三份文本已附上时授予一次基于结果的本项目追加检索。实测 2/12 超过方案的 5%，再用 `NORTH-07` 命中北批次记录。实际用了 2 次本机工具、2 次原件读取和一次追加检索。全程在本机，原件和报告须从所属项目查看。

完成后按「下载 PDF 报告」看首页结论。点击「查看研究行动和原件 →」可核对动作与引用。五份成果包括 PDF、Markdown、报告 JSON、复现输入和本轮研究结果 JSON。刷新通过原请求回读，不重新计算。

## 同一工作台另两条路径

材料和公平性需要主机先装固定的公开资料包。普通 Git 检出不包含这些归档和旧项目账本。按 [Matbench 评分环境与目录准备](project/workbuddy/p3-oks-matbench-library-probe-20261123.md#在主机准备目录) 安装材料目录。取得经校验的 HMDA 封装和台湾 UCI 旧研究指标后，可用同一个 OKS 启动器把它们加入材料目录。

```bash
"$MATBENCH_PY" -B scripts/prepare_fairlearn_hmda_catalog.py \
  --base-catalog "$MATBENCH_CATALOG" --oks "$OKS_EXE" \
  --packet "$HMDA_PACKET" --old-metrics "$TAIWAN_METRICS" --output runs/judge-catalog
"$MATBENCH_PY" -B scripts/serve_local_workbench.py --root runs/judge-with-catalog \
  --port 18792 --enable-local-actions --research-catalog runs/judge-catalog/catalog.json \
  --oks-executable "$OKS_EXE"
```

`MATBENCH_PY` 是已安装材料固定评分组件及工作台依赖的 Python。其余变量指向主机已核验的文件。用 `prepare_fairlearn_hmda_catalog.py --help` 核对参数。 [HMDA 评分封装准备](project/workbuddy/p3-fairlearn-hmda-native-20261123.md#固定输入与复跑) · [台湾 UCI 留出指标及来源](project/workbuddy/w04-fairlearn-credit-loan-20261122.md)

打开 [带目录的项目总览](http://127.0.0.1:18792/#/overview)，选「按课题从知识库检索」。输入下表任一问题，点「资料核查」再点「授权并开始研究」。已准备好目录的两条路径均实际使用 1 次本机工具、1 次原件读取和 0 次拟合。无需手选原件行、样本或组。

| 可直接粘贴的题目 | 应核对的结果 |
| --- | --- |
| Matbench 钢材最大留出绝对误差匹配的 Citrine v3 原档中温度和屈服强度的数值和单位是什么？ | `mb-steels-101`，原档行 51047–51141，816 °C 与 1233.3 MPa。温度阶段和独立试样身份仍待补证。 |
| On the frozen 2019 Delaware HMDA and historical Taiwan UCI credit holdouts, comparing the validation-selected arm with the unmitigated baseline, did the maximum group error gap decrease in both and did female FNR also improve in both? | 两份留出记录的最大差距均下降。女性漏判率只在历史台湾数据下降。Delaware 13,481 条记录的女性漏判率从 25.28% 升至 27.40%。 |

## 固定对照和真实交付

[公开油耗固定与自主对照](project/workbuddy/evidence/uci-horsepower-fixed-adaptive.png)用同一张 398 行表和同一授权。两边均保留 392 对样本，Pearson r ≈ −0.778427。每一臂可打开资料包登记的同一份 UCI 官方原件。自主用 2 次工具，固定用 3 次并额外核对缺失值所在年份。若要现场复跑，从 [UCI Auto MPG 原档](https://archive.ics.uci.edu/static/public/9/auto+mpg.zip)准备核准 ZIP，使用已有本机文件生成资料包。

```bash
.venv/bin/python scripts/prepare_uci_auto_mpg_association.py \
  --archive /path/to/auto-mpg.zip --output runs/judge-auto-mpg-association.json
```

在总览选「上传已登记格式的资料包」，上传该 JSON，输入 `Are the two measured values related in this captured table? Check data quality first and investigate missing values if they could limit the comparison.`。设置 3 次工具、3 项行动、0 次原件读取和 0 次拟合。展开工具预算，仅勾选「核对表格质量、重复与声明分组」「查看零值与缺失集中于哪些组」「查看数值字段与目标的关联」。提交后点「按同等预算运行固定对照」，这一步单独授权伴随项目；再点「查看固定与接续对照 →」。

[UCI 油耗 Ridge 报告](project/workbuddy/evidence/uci-auto-mpg-research-report.pdf) · [UCI 原项目回看视频](project/workbuddy/evidence/uci-original-readback.mp4) · [GovInfo 本机新研究视频](project/workbuddy/evidence/govinfo-new-run.mp4) · [四类实测、用量与局限](project/workbuddy/research-loop-20261124.md)

这些本机路径的已列运行没有付费模型调用。公开取件、项目原件读取、本机工具与实际拟合分别记账，未知历史现金费用保留未知。AgentArts 已有独立的西南-贵阳一历史草稿与运行用量记录。将本机新版的四条路径下放到 AgentArts，仍需在可登录区域实际运行，并保存该次平台回执、资源用量与计费状态。 [历史 AgentArts 回执和用量](project/workbuddy/agentarts-title17-20261122.md)
