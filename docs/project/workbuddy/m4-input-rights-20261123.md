# M4 Hourly 原件来源与再分发权限

2026-11-23 · W04 · 核对本轮 ESRNN 118、FForma 245 与 Naive2 复算输入

## 可以确认的使用范围

M4 组织方 `Mcompetitions` 以仓库 OWNER 身份在数据许可问题下答复，竞赛收集的数据完全开放访问，可自由用于研究。该答复为 Hourly 数据和元数据的本地科研复算提供依据，未写出把原始 CSV 重新打包公开分发的范围及条件。UNIC 官方竞赛页链接到同一个主办仓库。 [数据许可答复](https://github.com/Mcompetitions/M4-methods/issues/16#issuecomment-455762945) · [UNIC 竞赛页](https://www.unic.ac.cy/iff/research/forecasting/m-competitions/m4/)

三份预测可从主办方公开档案和 Nixtla 镜像取得。两仓在核定提交没有覆盖这些原件的仓库级许可，主办仓 `Dataset`、`Point Forecasts` 和镜像 `forecasts` 在固定树中也无数据许可文件。按这些目录核查 `LICENSE` 路径的提交历史，无记录。主办方的数据答复未提及选手提交的预测或 Naive2 基准输出，未查到 118、245、Naive2 的再分发授权。缺项是主办方或对应权利人对这些精确文件及派生切片的明确分发条款。 [主办仓固定树](https://github.com/Mcompetitions/M4-methods/tree/6c1067e5a57161249b17289a565178dc7a3fb3ca) · [Nixtla 固定镜像](https://github.com/Nixtla/m4-forecasts/tree/e3dce409604c55f1f588f02db439b4cbe9a482a3)

本轮 `datasetsforecast` 1.1.0 的包元数据和该版本源码 `LICENSE` 均写明 MIT，适用于评分器软件及其文档。主办方在另一问题答复中同意使用 `Benchmarks and Evaluation.R`，并建议引用竞赛论文。245 的原方法包 `DESCRIPTION` 写明 GPL-3。118 原方法压缩包未找到明确许可声明。以上材料各自涉及代码，三份预测原件的许可需要单独核对。 [评分器 1.1.0 许可](https://github.com/Nixtla/datasetsforecast/blob/302772dd5858886f09caa817fca6b7a47e84cf35/LICENSE) · [评测代码答复](https://github.com/Mcompetitions/M4-methods/issues/28#issuecomment-1080439391) · [118 原方法目录](https://github.com/Mcompetitions/M4-methods/tree/6c1067e5a57161249b17289a565178dc7a3fb3ca/118%20-%20slaweks17) · [245 原方法目录](https://github.com/Mcompetitions/M4-methods/tree/6c1067e5a57161249b17289a565178dc7a3fb3ca/245%20-%20pmontman)

## 本轮实际使用的字节

三份数据的 Git blob 与 `Mcompetitions/M4-methods` 固定提交 `6c1067e5a57161249b17289a565178dc7a3fb3ca` 相同。训练集和测试集分别来自首次上架的 `d44ad82` 与 `fdeb3b1`，元数据来自 `b8f0198`。三份预测 ZIP 的 Git blob 与 Nixtla 镜像首次上架提交 `e3dce409604c55f1f588f02db439b4cbe9a482a3` 相同。 [固定 Dataset](https://github.com/Mcompetitions/M4-methods/tree/6c1067e5a57161249b17289a565178dc7a3fb3ca/Dataset) · [固定 ZIP](https://github.com/Nixtla/m4-forecasts/tree/e3dce409604c55f1f588f02db439b4cbe9a482a3/forecasts)

| 原件 | 云端复算输入 SHA-256 |
| --- | --- |
| `Dataset/Train/Hourly-train.csv` | `ea59b7783573c49077a835ab6465c7d66f1474783360f310988a9a737fbca62f` |
| `Dataset/Test/Hourly-test.csv` | `71a57fccb15e534d973626ada4fb87febf789e9317715b7cc6dd3b5f90db6f42` |
| `Dataset/M4-info.csv` | `26a75cc9b9f65e351b39b0bdbb7e3464ac837df0baf541ab55abdd2ba1a14c88` |
| `forecasts/submission-118.zip` | `6ec1d74edf72fc6dff0c00fdabef8a89e09ea52b1a9a3a8df38e9d6c01395114` |
| `forecasts/submission-245.zip` | `bc7d38a59d3746aa44d016b7ed03ba0e69f98f48c1bdebb92cc9bb8741a1d0f5` |
| `forecasts/submission-Naive2.zip` | `120efea982b419e0f989505249ade55cdbd0727ea8597f75bdf7bef25b05867c` |

逐字节比对主办方同号 RAR 内的唯一 CSV 和 Nixtla ZIP 内的 CSV。118、245、Naive2 分别为 29,157,134、32,802,761、23,409,576 字节，三项均一致。主办方提交表将 118 归于 Smyl／Uber Technologies，245 归于 Montero-Manso 等／University of A Coruña 与 Monash University。Naive2 是竞赛基准。此对照确认了重新压缩前后的文件来源。 [主办方预测原档及提交表](https://github.com/Mcompetitions/M4-methods/tree/6c1067e5a57161249b17289a565178dc7a3fb3ca/Point%20Forecasts) · [竞赛论文](https://doi.org/10.1016/j.ijforecast.2019.04.014)

## P4 交付边界

两臂本地报告中的 `input.json` 和 `report.json` 均内嵌 `source_packet.assets`，包括训练集、测试集、元数据、Naive2 ZIP 和本臂 Hourly 预测投影。完整报告包继续保存在本地。对外复现说明使用固定上游原件链接、哈希、命令和汇总分数，复核者可从发布者处取得输入。 [原评分复算说明](m4-recompute-20261121.md) · [项目原入口](local-loop-20261122.md#m4-官方评分进入项目控制器)
