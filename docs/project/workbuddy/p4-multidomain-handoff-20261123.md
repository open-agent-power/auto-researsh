# GovInfo 与 Matbench 同一资料库的实跑交付

在同一工作台、同一个 OKS 0.6.23 目录和同一浏览器依次启动两个项目。每次只提交研究问题、资料入口、原请求 ID 和一次工具授权。两种配方均根据当前入口和真实召回选出。错选 GovInfo 入口来问材料问题时，项目留空，召回为 0；将材料的读取上限设为 0 时，工作台保留填写值并阻止提交。

| 资料入口 | 项目中的实际执行 | 原件和结果 |
| --- | --- | --- |
| GovInfo 2025 Title 17 § 19.01 | 1 次 OKS 召回，1 次表格审计，1 次来源读取 | 原件题头 `# § 19.01 [Reserved]` |
| Matbench steels · Citrine v3 | 1 次 OKS 召回，1 次官方评分，1 次按结果的来源读取 | 312 条留出预测，实际最大误差出在 `mb-steels-101`，后续读取 Citrine `/542`、51047–51141 行 |

两个项目的原件下载各自匹配审核摘要。刷新后，材料原件字段和两个项目仍可回读。配对实跑另保留固定和自适应两臂，每臂 1 次评分和 1 次来源读取，结果一致。试样身份和温度所属阶段待证。 [配对与进程恢复](p3-oks-matbench-native-independent-20261123.md)

## 安装包回读与再执行

从固定提交 `b0f9db4` 的 Git 导出构建 wheel，将它以 `--no-deps --target` 安装在单独的包目录。依赖沿用已验证的统一 CPython 3.12 环境。确认运行从安装目录导入 Auto Research，逐一核对 wheel 清单中 228 项与包内长度和哈希。wheel 为 1,606,161 字节，SHA-256 `951bf9d2261d240e9e7136f2f53c201d1e1e89184a956afda27a1d85803e9cd9`。随包数据是已署名的 Matbench steels 源快照。 [依赖环境及原件许可](p4-unified-local-runtime-20261123.md)

从新安装的包启动工作台，再次实际执行上述两个入口，每个完成 1 次工具和 1 次原件读取。同请求重放返回同一结果。随后在只读操作入口回读早先浏览器两个项目的工作区副本，工作台及副本共核对 30 个文件路径，文件内容与原件未改。新增模型调用为 0。 [资料库准备与本机正常入口](p3-oks-matbench-library-probe-20261123.md#在主机准备目录)

最终源候选 `8a2b34e` 的 wheel 独立构建两次，逐字节一致。选择 `uv pip install --no-deps --link-mode copy --target <目录> <wheel>` 后，从目标包启动服务。Chrome 实际收到正常首页、JS 与 CSS，逐项检查取回字节。应用静态文件需以普通单链接文件安装。测试过的默认链接安装会被静态读取校验拒绝。复制安装又实跑了 GovInfo 和 Matbench，并从该 Matbench 项目正常导出 PDF，报告包含五折结果六列，下载哈希对应原快照。导出前后项目和用量一致，新增研究行动为 0。原件核对卡继续提供 816 °C、1233.3 MPa 和两类待补材料。 [运行环境和 SDK](p4-final-runtime-candidate-20261123.md)

同一安装后的工作台另从浏览器上传两份已封存资料包。Delaware HMDA 完成一次评分及一次原件读取，验证 13,481 条留出预测、24 个混淆矩阵单元与原验证文档。M4 ESRNN 118 完成一次评分，三个指标吻合官方断言，在补原件处等待，原件读取为 0。四个项目均在同一个本机实例保存，新增拟合及模型调用为 0。 [HMDA 原档复跑](p3-fairlearn-hmda-native-20261123.md) · [M4 公开评分](m4-recompute-20261121.md)

`eb3351e` 定版加入原文比较词的否定检查。该版本 wheel 和运行 ZIP 各自两次构建字节一致。复制安装后实际加载网页文件，回读上述四个同库项目，55 个原账文件保存原字节。对 `no greater than 12 months` 核对原句和方向通过，新增研究行动为 0。 [独立范围验证](govinfo-prospective-clause-scope-20261123.md)

最终 `7c36baa` 安装包又验证了已保存两臂的精确配对和原档下载。40.67 秒回看录屏记录在新浏览器打开对照、下载完整原件和刷新。两类待补证据仍可见，32 个归档文件逐字节相同，浏览器提交和新增研究行动均为 0。同一安装包从 CLI 回读原请求时没有配置 OKS，17 个项目文件保持原字节。 [目录与无目录回读](p3-oks-matbench-library-probe-20261123.md)

## 可复核材料

云端本机 `runs/continuous-20261123-second/` 保留回执和录屏。19.25 秒 H.264 录屏依次展示问题、授权、配对和已读取的原文。脱敏 ZIP 带六项材料，完整校验文件集合、体积、UTF-8 文本筛查和哈希。两臂对照截图另经实际目视核对。完整研究原件、模型、输入包和本机存储留在原授权环境。 [材料校验脚本](../../../scripts/verify_redacted_delivery.py)

| 本机文件 | SHA-256 |
| --- | --- |
| `multidomain-catalog/browser-verification.json` | `da68162d62de657ecec321fdde26a926255af5ccbb88fb192a0ceca410c04ad4` |
| `p4-current-release/verification.json` | `92b446a9a060e269de959b32308a064b51f64f4b8896d6e31aa8dde527714e5e` |
| `p4-final-release-8a2b34e/wheels-a/agentarts_autoresearch-0.1.0-py3-none-any.whl` | `b8859239c77f7d457fb3e05ee5b3ad876611135bedd1f9a8c0286b6fab10c3d0` |
| `p4-final-release-8a2b34e/runtime-context.zip` | `3b4048d5d597dc586ef172df3452f6c257730bb42fd64e0fc9c1fb8878877f49` |
| `p4-final-release-8a2b34e/browser/matbench-final-package-report.pdf` | `1f1aca2e1befab355ca33edd1e7c46a8f9d15b21752a89defffb4501c06bbd8d` |
| `p4-final-release-eb3351e/wheels-a/agentarts_autoresearch-0.1.0-py3-none-any.whl` | `ce538323cb903f65cb84020aa7eacd68bef6a9e95f47a5b2fb887603f7c4e812` |
| `p4-final-release-eb3351e/runtime-context.zip` | `07bdb9553170bf81f88c9c905fc8cf2563663c6432a67cb28257d2011b389431` |
| `p4-final-release-7c36baa/wheels-a/agentarts_autoresearch-0.1.0-py3-none-any.whl` | `20e8a69a2ff86f90655b0373c69d4361bafd52b3da290a31a5a5535d3c93f335` |
| `p4-final-release-7c36baa/runtime-context.zip` | `58399ca96769a5656311481317b1e49263a69508c5909b662e2ca317b340b85d` |
| `p4-multidomain-handoff/auto-research-multidomain-handoff.zip` | `877c776cf3645a97f6c5302b536e68cdfbe453feb4f8b38a04f181928444b08b` |
| `deferred-matbench-browser-final/matbench-library-workbench.mp4` | `787ae48c343f75f45c9f61769a668725c744228ab2aa4f406c8f82fedd801ff4` |
| `p4-final-readback-video/matbench-saved-study-readback.mp4` | `f10051fe62faf7df4e520b75530edd2b6be9269f57afad5c8053905ffb1a3a08` |

赛题平台材料另保留七节点配置和三项等待或错配控制。独立 101 材料诊断已核验本机代码节点及实际原件。中国站材料线上运行、平台原生回流和 ARM64 发布仍待真实平台验收。 [AgentArts 接续准备](p4-agentarts-material-staging-20261123.md) · [101 单例交接](p4-agentarts-matbench-101-handoff-20261123.md) · [ARM64 依赖和构建条件](p4-arm64-dependency-feasibility-20261123.md)
