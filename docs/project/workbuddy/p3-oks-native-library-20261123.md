# 从核准资料库开始原生研究

本机工作台已提供显式启用的资料库入口。用户提交研究问题、目录入口和一次工具授权。固定版本 OKS 校验原件与配方后，工作台使用已有开始研究流程保存并执行原请求。实跑从 GovInfo § 19.01 找到 `[Reserved]` 标题，第一轮完成盘点，第二轮绑定第一轮动作并读取原件。 [资料库固定样本与来源](p3-oks-approved-source-entry-20261123.md)

| HTTP 入口 | 字段与影响 |
| --- | --- |
| `GET /api/local-workbench` | `research_start.library_entries` 包含已核准的 `entry_id`、`label`、`scope`，由主机启动配置提供 |
| `POST /api/local-workbench/research-start-library` | 同源动作要求原 `request_id`、`question`、`entry_id` 与既有 `authorization`，完整 JSON 不超过 8 KiB |
| `GET /api/local-workbench/research-start/<request_id>.json` | 已受理启动保存 `intent.library.request`、`request_sha256` 及 `resolution`，返回原生结果与 `result.library` 来源证明 |
| `POST /api/local-workbench/research-start-resume` | 仅需原 `request_id`，可在当前服务没有配置目录时恢复已受理动作 |

未知入口、问题范围不符或 OKS 缺原件时，资料库 POST 返回 `status: "waiting"`、`project_id: null` 和 `library.code`。项目和额度未受理，原 ID 可用于修正后再次提交。已经受理的原 ID 会核对原问题、入口和授权，修改其中一项返回 `IDEMPOTENCY_CONFLICT`。等待结果没有起始项目；若已受理但服务中断，按原请求查询或恢复。原生固定对照仍由用户单独确认，使用同一原件和额度。 [原生开始与恢复接口](../../local-workbench.md#从已核验资料包启动研究)

启动目录入口需同时传入 `--enable-local-actions`、`--research-catalog` 和 `--oks-executable`。目录与可执行件均由主机配置，客户端提供目录 ID。收到有效查找结果后，原公开请求、解析摘要和原生封存资料在单一协作写锁中受理，先于发布项目和执行动作。`preparing` 阶段已有可恢复的输入。并发重复在写锁占用时收到 `PROJECT_BUSY`，原请求重试复用已受理记录。候选 Raw 与配方卡的完整 OKS 日志留在主机侧。 [后端绑定](../../../src/autoresearch/workbench_research_library.py)

## 实际运行与恢复

准备与固化资料一致的 GovInfo XML 以及固定版本 OKS 0.6.23。先准备主机目录，再于独立终端运行本机工作台。

```bash
python -B scripts/run_oks_source_entry.py --prepare-catalog --xml "$CFR_XML" --oks "$OKS_EXE" --output "$LIBRARY"
python -B scripts/serve_local_workbench.py --root "$MANAGER" --port 18856 --enable-local-actions \
  --research-catalog "$LIBRARY/catalog.json" --oks-executable "$OKS_EXE"
python -B scripts/run_oks_source_entry.py --library --output "$CHECK" --port 18856
```

关闭服务后，以同一个 `--root`、`--enable-local-actions` 和新端口 `18857` 启动。使用 `python -B scripts/run_oks_source_entry.py --replay --output "$CHECK" --port 18857`，核对原状态、原件、动作与用量。

此次实跑先提交错误节号并等待，再以同一 ID 修正。更改前未建项目，更改后记录盘点 1 次、来源取证 1 次。配置版进程共一次真实 OKS recall，重启恢复与请求重放均新增 0 次 recall、0 次研究动作。进程跟踪只见回环 IPv4 和本机 NSS。模型与付费调用为 0。 [复跑脚本](../../../scripts/run_oks_source_entry.py)

云端原始回执保留在忽略目录 `runs/oks-native-library/verified/`。其中 `native-record.json` 的 SHA-256 为 `7ce256954ca122ed378f0824c565cc67627e9a10759b5583307e8b8212b47f57`。

本轮回归 30 项通过，覆盖资料库、原生开始与固定对照、补原件、同段数值复核，以及写锁占用和受理后恢复。
