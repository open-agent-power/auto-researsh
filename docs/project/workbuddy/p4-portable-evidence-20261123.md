# P4 · 干净安装、留档回读与脱敏交接

2026-11-23 从 `4ab572e4d2e36ff1e38ed7d921309e8738e82680` 导出固定源码，用 Python 3.12.14 和 uv 0.13.9 构建 `agentarts_autoresearch-0.1.0-py3-none-any.whl`。wheel 共 1,563,294 字节，SHA-256 为 `a05c310754ebbf7003307f12ceb81f5150e443e05b104b5bf08217c45d7c1802`。逐字校验 `RECORD` 列出的 218 个文件摘要和长度。唯一数据工件为已署名的 Matbench steels 数据快照，8,836 字节，许可为 CC BY 4.0，说明随 wheel 安装。 [数据许可和原件出处](../../../src/autoresearch/data/README.md) · [上一轮干净安装](p4-local-reproducibility-20261123.md)

## 保留项目副本的回读

安装到隔离虚拟环境，按项目记录使用 NumPy 2.2.6、SciPy 1.18.1、scikit-learn 1.8.0。离线复制安装后，21 个包的依赖检查通过。工作台从该 wheel 启动回环 HTTP，操作入口关闭，读取已验证的 `browser-manager-v2` 副本。

| 检查 | 已核结果 |
| --- | --- |
| 工作台首页和包资源 | 首页与工作台元数据返回 200，JS 和 CSS 与安装包资源逐字节一致。 |
| 自主与固定留档 | 3 个启动回执及 3 个配方批次均与各自原账本一致。已有 1 个 Matbench 自主项目和 1 对表格项目。表格两臂的资料包指纹、比较键和授权一致，自主侧 1 次工具和 1 次来源读取，固定侧 2 次工具和 0 次来源读取。 |
| 行动和原件 | 6 个行动工件逐字节匹配对应项目文件。两个批次限定原件下载分别为 2,257,819 字节和 3,192 字节，均逐字节匹配实际授权输入，另用原件 SHA-256 核了一次。 |
| 失败对照和状态 | 请求其他批次的行动返回 404，禁用操作时提交恢复返回 405。副本当前活动项目没有保存 PDF，下载返回 404。副本和原经理目录的 36 个文件摘要均保持一致。 |
| 程序外连与额度 | 工作台回读有 23 次回环连接和 0 次外部连接，新增研究行动为 0。 |

回执 `smoke-result.json` 的 SHA-256 为 `59768c03a7b9d49448c28001c3752a7ae9a1b0fda4d051df957670521b259eb3`。发行检查目录另保留原始 `strace` 记录、已安装依赖全表和 `verify_installed_manager.py`。检查用的项目副本及完整原件由获授权的云端目录提供。公开交接包包含上述回执及 wheel 清单审计。

## 复跑安装与本地 SDK

在仓库根目录导出固定版本。离线安装使用之前取得的公开依赖缓存。空缓存的机器可先从包索引取得相同版本的依赖。

```bash
release=$(mktemp -d "${TMPDIR:-/tmp}/autoresearch-p4.XXXXXX")
mkdir "$release/source" "$release/wheels"
git archive 4ab572e4d2e36ff1e38ed7d921309e8738e82680 | tar -x -C "$release/source"
uv build --offline --wheel --out-dir "$release/wheels" "$release/source"
uv venv --python 3.12 "$release/venv"
wheel="$release/wheels/agentarts_autoresearch-0.1.0-py3-none-any.whl"
uv pip install --offline --link-mode copy --python "$release/venv/bin/python" \
  "$wheel[sources,reports]" numpy==2.2.6 scipy==1.18.1 scikit-learn==1.8.0
uv pip check --python "$release/venv/bin/python"
sha256sum "$wheel"
"$release/venv/bin/python" -I -B -c 'import autoresearch; print(autoresearch.__file__)'
```

用获授权的保存目录复制一份经理目录，调用安装包的 `create_project_server(local_workspace=LocalWorkbench(copy), allow_local_actions=False, port=0)`。从 `/api/local-workbench` 获取只读概要，再访问相应 ID 的 `research-start/<id>.json`、`recipe-batch/<batch_id>.json`、`recipe-batch/<batch_id>/artifacts/<action_id>.json` 和 `recipe-batch/<batch_id>/originals/<action_id>/<source_id>`。按回执核方法、比较键和行动文件 SHA-256，并核原件 SHA-256。 [原生工作台使用说明](../../local-workbench.md)

另建虚拟环境，以 `--link-mode copy` 从公开包索引安装相同 wheel 的 `[sources,reports,runtime]` 和上述三个数值库。69 个包的依赖检查通过，成功导入 `AgentArtsRuntimeApp` 0.1.8。用 `AUTORESEARCH_WORKSPACE` 指定空目录，`AUTORESEARCH_BIND_HOST=127.0.0.1`，`AGENT_RUN_PORT` 指定本机空闲端口，再由安装后的 `autoresearch-runtime` 启动。实跑两次独立进程，经 `/ping` 和 `/invocations` 创建只读回查的 Matbench campaign，固定方法为 `external_agent_proposal_v1`，重启后同一请求和状态一致。超长输入返回 413，缺少会话头和换会话命名空间均被拒绝。拟合和外部连接均为 0，平台 Trace 字段为 false。 [赛题材料及平台验收要求](../../research/submission-plan-20261130.md)

## 脱敏 ZIP 的独立校验

在空目录运行标准库脚本。两个期望摘要应来自独立记录的交付清单或可信提交，校验过程从 ZIP 直接读取，无需解压或访问项目原件。脚本核完整文件列表、SHA-256、字节数和 ZIP 成员类型。文本筛查标出本机绝对路径、常见凭证形态及已知原始输入字段。媒体需另行检查画面内容，文件校验及文本筛查只覆盖当前交接包可见范围。 [独立校验脚本](../../../scripts/verify_redacted_delivery.py)

```bash
python -I -B /path/to/verify_redacted_delivery.py autoresearch-portable-redacted.zip \
  --archive-sha256 a7659bfdcba7ddf883239860a0d68316d87d76f37b7b44726a51d407d59f40f6 \
  --manifest-sha256 ce414613e4c6e44c73820e60241516c3532107e467638b5e66e88fe418ddd67c
```

脱敏候选 ZIP 共 74,465 字节，19 个载荷文件通过。旧交接包同样有 19 个载荷文件且哈希一致，其中 3 份 Markdown 含云电脑绝对路径。候选包替换这些机器依赖路径，省去两份本地媒体，新增已安装工作台回读和 wheel 内清单核对。M4 数据及排行榜归档、Citrine 和 HMDA 研究原件及私有项目目录均未入包。15 个失败对照检验了 ZIP 和清单错配、同长度文件被改、额外原始文件、凭证形态、嵌入原件、路径穿越、重复成员和符号链接。 [M4 原件分发范围](m4-input-rights-20261123.md)

本轮材料支持独立回读和本机 SDK 的边界。AgentArts 云端平台原生 Trace、实时 OKS、材料课题真实云上运行、提交用视频和队伍材料仍需按赛题要求收齐。 [赛题提交要求](../../research/submission-plan-20261130.md)
