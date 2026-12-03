# P4 · 云电脑上的本地交付复核

从固定提交 `02ecc9af27d1a92d8d0017c2877173f52b629d25` 构建 `agentarts-autoresearch 0.1.0` wheel，安装到不继承系统包的 Python 3.12.14 虚拟环境。实际服务从该安装包加载源码和前端，回读独立 Matbench 项目副本。wheel SHA-256 为 `c1a7e31b1c2211747030e26d51dd01533db93ddc385368d568c654adfae4be56`。 [原生两轮的项目准备与复跑](w04-matbench-steels-20261122.md#从干净克隆复跑原生两轮)

| 已核事实 | 实际结果 |
| --- | --- |
| 安装包的首页、JavaScript 与 CSS | 回环 HTTP 返回 200，JS 和 CSS 每字节与安装包资源一致。 |
| 同一项目的两轮记录 | 保存批次保持原回复，`materials.matbench-steels-published-score` 和 `research.source-selection` 的下载工件分别与项目原字节相同。 |
| 报告和只读请求 | 从上述已保存状态导出 4 页 PDF，HTTP 可下载和解析。禁用操作的工作台拒绝 POST，状态码 405。 |
| 本地用量 | 项目原件 18 个文件的摘要保持一致。验证期间新增研究行动及程序外连均为 0。 |

回执位于本机 `/workspace/scratch/p4-release-review-02ecc9a/smoke-result.json`，SHA-256 为 `3c434c00e1278b6ec768b38bbb39442abc088c87db4a9b42429b0f77dbea2c25`。此前在 `770ae08` 验证时，默认解析到更新的 NumPy 和 scikit-learn，旧项目导出触发 `CODE_CHANGED`。Linux 下 uv 默认硬链接还触发静态资源的独占文件检查，首页返回 500。复核使用原项目的数值库版本并以复制方式安装 wheel，保留了两次失败记录。

## 复核安装

从产品仓库根目录运行。数值库版本与本次保存项目对应，其他已保存项目沿各自的运行依赖。复跑包安装与既有项目副本的读取可分别检查。

```bash
release=$(mktemp -d /workspace/scratch/auto-research-release.XXXXXX)
mkdir "$release/source" "$release/wheels"
git archive 02ecc9af27d1a92d8d0017c2877173f52b629d25 | tar -x -C "$release/source"
uv build --wheel --out-dir "$release/wheels" "$release/source"
uv venv --python 3.12 "$release/venv"
wheel="$release/wheels/agentarts_autoresearch-0.1.0-py3-none-any.whl"
uv pip install --link-mode copy --python "$release/venv/bin/python" \
  "$wheel[sources,reports]" numpy==2.2.6 scipy==1.18.1 scikit-learn==1.8.0
uv pip check --python "$release/venv/bin/python"
"$release/venv/bin/python" -I -B -c 'import autoresearch; print(autoresearch.__file__)'
```

用已保存项目副本启动安装包的 `create_project_server`，传入该副本的 `LocalWorkbench` 与 `allow_local_actions=False`。读取首页、包静态资源、批次记录、批次的两个工件和项目 PDF，核对项目快照与原工件摘要。需要从材料开始创建新项目时，沿固定资料重跑该案例。 [工作台启动与操作范围](../../local-workbench.md#启动与范围) · [原生项目复跑](w04-matbench-steels-20261122.md#从干净克隆复跑原生两轮)

## 平台和材料证据

GovInfo 教育卷本机重建过两次代码节点和输入，固定原件的 SHA-256 与前轮一致，两次输出逐字节一致。带原文的两臂均取回 § 32.3 的 30 天规定，留出原文的控制等待且未追加读取。现有报告记载历史 AgentArts 试跑和 39 秒录像。该录像、原控制台结果、队伍 Word 和团队合照未随此次源码克隆迁入。平台实时 OKS、原生回执自动回流及本期材料课题的云端运行仍待平台证据。 [历史 AgentArts 演示与材料](govinfo-education-demo-20261122.md) · [团队提交验收](../../research/submission-plan-20261130.md)

本轮另存本地交接候选 `runs/continuous-20261123/p4-local-evidence/autoresearch-local-evidence-20261123.zip`。在空目录解压，19 个文件长度和 SHA-256 均与清单一致。包内含 22.72 秒工作台浏览录像、双臂及干净安装的回执摘要，M4 仅随包提供复算摘要。 [M4 原件与分发条款](m4-input-rights-20261123.md)
