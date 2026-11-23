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

## 可复核材料

云端本机 `runs/continuous-20261123-second/` 保留回执和录屏。19.25 秒 H.264 录屏依次展示问题、授权、配对和已读取的原文。脱敏 ZIP 带六项材料，完整校验文件集合、体积、UTF-8 文本筛查和哈希。两臂对照截图另经实际目视核对。完整研究原件、模型、输入包和本机存储留在原授权环境。 [材料校验脚本](../../../scripts/verify_redacted_delivery.py)

| 本机文件 | SHA-256 |
| --- | --- |
| `multidomain-catalog/browser-verification.json` | `da68162d62de657ecec321fdde26a926255af5ccbb88fb192a0ceca410c04ad4` |
| `p4-current-release/verification.json` | `92b446a9a060e269de959b32308a064b51f64f4b8896d6e31aa8dde527714e5e` |
| `p4-multidomain-handoff/auto-research-multidomain-handoff.zip` | `877c776cf3645a97f6c5302b536e68cdfbe453feb4f8b38a04f181928444b08b` |
| `deferred-matbench-browser-final/matbench-library-workbench.mp4` | `787ae48c343f75f45c9f61769a668725c744228ab2aa4f406c8f82fedd801ff4` |

赛题平台材料另保留七节点配置和三项等待或错配控制。中国站材料线上运行、平台原生回流和 ARM64 发布仍待真实平台验收。 [AgentArts 接续准备](p4-agentarts-material-staging-20261123.md)
