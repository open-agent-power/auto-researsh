# W03 Windows 项目入口与 M4 离线评分

2026-11-22 · 本地开发基线 `73e848e71bcfab9e3eb02dc66364498c3ba578ed`。GitHub SSH 拉取后 `HEAD...origin/main` 为 `0 0`。开发改动在本地工作区。

## 正常项目调用

- 普通项目导入不再要求 G5 的 `fcntl`。调用原 G5 读取入口时，缺少 `O_NOFOLLOW` 的宿主返回 `unavailable`。G5 账本和评分脚本保持原字节。
- 项目身份仍读取四个历史合成时间模块的源码计算指纹。Windows 普通项目创建时无需执行这些模块的校验器。现有项目继续按已登记代码身份处理。对旧项目的写操作如返回 `CODE_CHANGED`，使用现有显式升级流程。
- 同一组 151 个 Python 入口的静态扫描中，顶层可达 POSIX 导入阻塞由 26 项降至 8 项。剩余入口含直接导入 POSIX 模块的历史运行器。扫描口径与实际命令结果分别记录。

Windows 实际命令回执保存在本机忽略的 `runs/` 目录。

| 验收 | 结果 | 回执 |
| --- | --- | --- |
| 来源封存、创建、选择上下文、执行、原 ID 重放 | 软件原件检查完成。子请求不变，工具计数 0 → 1 → 1，重放前后的项目状态相同 | `runs/windows-project-entry-20261122-wub0_wza/receipt.json` |
| 主审计、按配方执行、重放、等待 | 四行合成表格触发 `tabular-group-first`，选择 `data.grouped-quality-profile`，随后无可用候选时等待。工具计数 0 → 2 → 2 → 2 | `runs/windows-recipe-entry-20261122-xl7y6s4h/receipt.json` |
| 报告导出 | JSON、Markdown、PDF 和输入记录导出成功，`input.json` 可回查配方决策与请求 | `runs/windows-recipe-entry-20261122-xl7y6s4h/report/` |

Windows 五组回归共执行 48 项，47 项通过，1 项 POSIX 原件读取测试按宿主条件跳过。该原件读取测试组在 WSL Ubuntu 上 13 项全部通过。静态扫描器自检 17 项全部通过。表格运行使用工程夹具。

## M4 离线评分

使用 `datasetsforecast 1.1.0` 的 `M4Evaluation.evaluate`。离线入口先核本地文件，复制到独立临时目录，记录所用文件的大小和 SHA-256，从原数据重建评分缓存。Naive2 压缩包满足上游目录检查，评分读取解压后的 CSV。缺文件或布局版本不一致时返回前置缺失。拦截下载函数后重跑两臂，下载调用数为 0，原数据目录文件摘要一致。

```powershell
./.venv/Scripts/python.exe -B scripts/m4_upstream_recompute.py --offline --json --arm esrnn118
./.venv/Scripts/python.exe -B scripts/m4_upstream_recompute.py --offline --json --arm fforma245
```

| 公开提交 | SMAPE | MASE | OWA |
| --- | ---: | ---: | ---: |
| ESRNN 118 | 9.328443 | 0.893046 | 0.440163 |
| FFForma 245 | 11.505702 | 0.818598 | 0.483841 |

六值与 W02 回执一致，均满足纯绝对容差 `1e-3`。离线回执含实际输入指纹、版本和缺文件负例，见 `runs/m4-offline-20261122-6fu690xn/receipt.json`。这是公开预测评分复算。 [W02 运行记录](m4-recompute-20261121.md)

评分器 1.1.0 的包元数据标注 MIT。原赛题数据仓库和预测归档仓库的 GitHub API 均返回 `license: null`，输入的再分发条款仍待定位。本轮使用本机已有文件。 [评分器包](https://pypi.org/project/datasetsforecast/1.1.0/) · [赛题数据仓库元数据](https://api.github.com/repos/Mcompetitions/M4-methods) · [预测归档仓库元数据](https://api.github.com/repos/Nixtla/m4-forecasts)

## 接续

1. 产品接入角色将本地评分函数接入项目正常执行路径。固定参与计算的输入、评分器版本和提交身份，按原请求保存得分回执及行动耗用。
2. 独立评审核对直跑和项目调用的六项指标、输入指纹及缺文件表现。重放同一请求，检查子请求、产物和工具额度。主控据回执更新 M4 配方状态。
3. 上游工作流角色继续核 BEIR SciFact 的官方示例及独立索引条件。M4 产品接入复核结束后，将同一调用办法带到其他上游配方。

本地验证使用合成项目和已有 M4 输入。AgentArts 平台和真实自主推进当前待验收。WorkBuddy 三小时自动化沿用暂停状态。
