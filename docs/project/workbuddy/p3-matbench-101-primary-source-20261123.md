# Matbench mb-steels-101 的温度与试样原始出处

Citrine v3 `/542` 的 816 °C 仍待确认具体工序或试验阶段，实际试样或炉批号也待确认。版本 3 的目录已核对数据提供者、归档文件和登记人。目录称该数据由 Cambridge University 和 Intellegens 的 Gareth Conduit 提供，同一页列 Saurabh Bajaj 为贡献者，只列 `steeldata_final-autopif_new.json`。本次保存的目录 HTML 共 15,415 字节，SHA-256 为 `a73dd5baccc67416ad8ba9ac9fb06f61e5bb848799953af062266c3e96b910ee`。目录公开说明没有逐行实验出处。 [Citrine 数据目录](https://citrination.com/datasets/153092/show_files/) · [Matminer 衍生数据说明](https://hackingmaterials.lbl.gov/matminer/dataset_summary.html#steel-strength)

## 本条已核对的身份

原档 SHA-256 `32603701bf9291cd525deee61e789a1c653c0932927dcec044c2947968cde7c5`。Matbench `mb-steels-101` 以公式与已知屈服强度对应 Figshare companion 第 100 个零基索引，再用 13 元素重量百分比及屈服强度唯一回连 `/542`、原行 51047–51141。该对象的原字节摘录 SHA-256 为 `93ccd19f12f62833b529af661f0f4d598edd16bc8421d3f52a59766d974384f9`。 [Citrine 原件](https://citrination.com/datasets/153092/version/3/file/548651) · [Figshare companion](https://ndownloader.figshare.com/files/13354691) · [工作台原件定位](p3-matbench-original-locator-20261123.md)

| `/542` 属性 | 原值 | 属性中附带的条件 |
| --- | ---: | --- |
| Yield strength, YS | 1233.3 MPa | Temperature 816 °C |
| Ultimate tensile strength, UTS | 1378 MPa | Temperature 816 °C |
| Elongation | 24% | Temperature 816 °C |

该记录的 Ni 为 18.4 wt%、Mo 4.9 wt%、Co 7 wt%、Ti 1.77 wt%、Al 0.15 wt%。842 个原始对象顶部字段只有 `category`、`composition`、`properties`。这一化学组只在 `/542` 出现一次。固定匹配确认的是归档记录身份，试样、炉批和各步骤的温度定义仍需要原实验材料。检索时也尝试了约 179 ksi、200 ksi、24%、1500 °F。它们是由原值换算的检索线索，原表仍待取得。

## 排除的错配

- `/83` 也有 816 °C，对应的屈服强度是 2356.4 MPa。`/549` 也有 816 °C 和数值 1233.3，但该数值出现在抗拉强度，屈服强度为 1068 MPa，成分也不同。 [Citrine 原件](https://citrination.com/datasets/153092/version/3/file/548651)
- Conduit 参与的公开论文 §4.3 与表 5–6 使用 Granta MaterialUniverse 研究屈服强度和热处理编码，未提供与 `/542` 的对应关系。核过的 arXiv v1 文件 SHA-256 为 `14810727b504ecd5019b621cced1efe86d3297deba58a10716980ba272f0cbc1`。 [作者论文](https://arxiv.org/pdf/1803.00133v1)
- Cambridge 公开材料研究表 1 的 C300 与 M350 都有与目标不同的 Ni、Ti、Mo 数据。该文件 SHA-256 为 `7d5cc8262471479ae77e0aa5868a23523ccbb8b5ffee852a38e9ee890a85695d`。 [材料研究表 1](https://doi.org/10.17863/CAM.26128)
- NASA SP-5051 表 36 的标题分别标明 1500 °F 固溶退火、900 °F 时效和室温拉伸，主体为另一些样本。NASA 另一份主报告表 2 则明确标注 U.S. Steel Heat 1-0347，Ti 为 0.42 wt%。两个原 PDF 均触发单文件 15 MB 限制。核过的 NASA 文本分别为 `206a7299e718c5c5a044baf2122151c17ae83c30729c5faf859cb349d82fe68a` 和 `1c7493da4fd87690acbdf46dd73af9c5e3b099d876aced1b336aaadf63578c3b`。 [NASA SP-5051 官方文本](https://ntrs.nasa.gov/api/citations/19690004861/downloads/19690004861.txt) · [另一炉批的原报告文本](https://ntrs.nasa.gov/api/citations/19670029482/downloads/19670029482.txt)

## 待补原件

| 类型 | 需要的原件与定位 |
| --- | --- |
| `dataset_row_to_primary_source_crosswalk` | 查数据提供者保留的逐行出处表，将 Citrination 153092 第 3 版、文件 548651、`/542` 对应到原论文或实验报告的表行、试样或炉批编号。若原交叉表缺失，需要有全部三项力学值、相容成分和记录元数据的唯一原始实验行。 |
| `row_bound_processing_or_test_record` | 查上一步所确认记录的工序记录、拉伸试验记录或原表标题，明确 816 °C 在该行的字段定义，并区分记录对应的合金设计、炉批和实际试样。 |

本轮是单独的工程查证，原 Matbench 研究项目的已用额度和行动账本未写入。机器可读回执为 `/workspace/scratch/matbench-101-primary/verification/typed-gap.json`，SHA-256 `df896651e45f3a5e86136ead64915d211d2551547c75ed76dde79fd22fe69e33`。原档重新定位可用现有 `scripts/check_matbench_steels_citrine.py` 复核。 [固定匹配脚本](../../../scripts/check_matbench_steels_citrine.py)
## 2026-11-24 数据集登记并入溯源

公开 DataCite 与 Materials Data Facility 的登记对应同一个数据集 DOI `10.18126/524z-vd6m`，由 Gareth Conduit 在 2022 年登记，声明含 312 条钢材记录，许可为 CC BY 4.0。MDF 元数据列出 `Dataset_steel_strength.csv` 的元素质量百分比、屈服强度、抗拉强度和延伸率等字段。此次直接核对到目录登记和字段清单。CSV 本体、原实验出处对应关系以及温度所处阶段仍需取得原件。 [DataCite](https://api.datacite.org/dois/10.18126/524z-vd6m) · [MDF](https://www.materialsdatafacility.org/detail/steel_strength_v1.1)

Matbench `mb-steels-101`、Figshare 零基索引 100 与 Citrine v3 的 `/542` 对上 13 项元素质量百分比及三项力学值。842 条 Citrine 记录只有该行的成分全匹配。`/542` 为屈服强度 1233.3 MPa、抗拉强度 1378 MPa、延伸率 24% 三项各附同一个 816 °C，字段名为 Temperature。要判明是试验环境还是加工／热处理阶段，仍需 `/542` 映射到原实验表行及该表温度字段的定义，以及标识同一独立试样或炉批的记录。 [Citrine v3 原件](https://citrination.com/datasets/153092/version/3/file/548651)
