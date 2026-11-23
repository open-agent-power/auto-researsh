# 用 OKS 资料入口启动原生研究

已用本机 OKS 0.6.23 查询固定的 GovInfo 资料入口。问题指定 2025 年度 Title 17 Volume 1 的 § 19.01，OKS 返回 Raw 中的 `# § 19.01 [Reserved]` 及两个已审核的配方引用。原件回到同一项目，第一轮清点 757 个节，第二轮读取原段并保存来源 SHA-256 和行定位。首次通过原生入口进行开始研究，覆盖两轮、单次授权和原请求重放。 [GovInfo 2025 年度原档](https://www.govinfo.gov/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml) · [OKS 固定源码](https://github.com/open-agent-power/open-knowledge-studio/tree/300f507b6e5594f1a2d30d1307f23a249dca0d35)

| 已完成动作 | 配方与结果 |
| --- | --- |
| 盘点 | `tabular-quality-audit`，使用从固定 XML 提取的节结构清单 |
| 取证 | `cited-document-source-review`，由第一轮动作身份继续，精确读取 `oks://raw/section-19-01.md` 第 1 行 |

原始 XML 的 SHA-256 为 `21fee0a14def642be08efa12d6a35dc3fb36bd606c73379b9b2600f5fda3e897`，原件标题投影为 `87029bf61f5d31cb0f9d9f5205734ec2941efa182934ceb4484cb8a006a1a1c6`。配方查到的是已核准标识和 Wiki 卡片，原生编译器执行固定实现。用量为盘点 1/1、来源取证 1/1、模型请求 0。本次实跑及进程重启时，网络系统调用只见回环 HTTP 与本机 NSS 探测。OKS 使用无外部连接器的 native 后端。

10 项拒绝对照均未登记项目或保留研究额度。错节、错子段、错卷题名、错年份、未知入口在检索前停止。对照目录实查返回了同样标记 Reserved 的 § 18.06，只允许目标 § 19.01。其余独立实查覆盖 Raw 为空、配方缺失、Raw 字节被改和配方卡字节被改。六次实际 OKS 检索包含一次成功和五次停止。 [实跑脚本](../../../scripts/run_oks_source_entry.py)

## 主机调用合同

主机启动时调用 `LocalOKSSourceCatalog.open(catalog_path, executable)`。目录清单 `local-oks-source-catalog-v1` 由管理员核准，记录 OKS 启动器 SHA-256、资料入口 ID、原档与封存数据包、Raw 投影及维基配方卡摘要。资料路径相对目录清单，读取拒绝链接和父目录跳转。固定 `oks 0.6.23` 的 POSIX 子进程以原生检索调用运行，每通道最多 4 条、输出 256 KiB、运行 20 秒。 [目录解析与限制](../../../src/autoresearch/oks_source_entry.py)

调用方只需 `entry_id` 和 `question` 即可执行 `resolve`，返回 `Resolution.receipt`。其中记录匹配的来源、定位、配方与摘要。`raw_recall` 供主机私下审计。成功后用 `Resolution.start_body(request_id, authorization)` 把解析的资料交给既有 `research-start`，沿用上游授予的工具与额度。等待状态只返回状态和原因。已受理后按原 ID 调用原生 resume，复用原资料与预算。 [开始研究接口](../../local-workbench.md#从已核验资料包启动研究)

范围预检要求问题包含已核准的唯一节号，且识别出的年份、英文 Title、CFR 前缀、Part 和 Volume 与目录一致。精确的 Raw 文件、归档标题、行定位和两个 Wiki 引用仍需验证。适用性、法律含义和自然语言未显式给出的限定由领域审查负责。当前目录桥支持 GovInfo 年度节标题及表格结构清单。

## 复跑

使用 `--prepare-catalog --xml "$CFR_XML" --oks "$OKS_EXE" --output "$CATALOG_DIR"` 可只准备核准的数据目录。实跑以下两条命令时使用新的本机工作台目录和预先下载、哈希一致的 GovInfo XML。

```bash
python -B scripts/serve_local_workbench.py --root runs/oks-approved-govinfo/native --port 18852 --enable-local-actions
python -B scripts/run_oks_source_entry.py --xml "$CFR_XML" --oks "$OKS_EXE" --output runs/oks-approved-govinfo/verified --port 18852
```

把同一根目录的服务重启在端口 `18853`，执行 `python -B scripts/run_oks_source_entry.py --replay --output runs/oks-approved-govinfo/verified --port 18853`。原生响应、选择工件、快照及使用量一致，重放新增 OKS 调用和项目动作均为 0。

本次运行保留在忽略目录 `runs/oks-approved-govinfo/`。`verified/verification.json` 的 SHA-256 为 `1b7a145ec0df73e0f8b8afd02050dac3ead2a4cee56dcaadaa3b8b9c64f3451b`。原生工作台和目录桥回归共 10 项通过。
