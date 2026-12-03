# AgentArts 第二领域材料流程的本机预检

从固定提交 `d063b6c521caddfd95724d0f245c37efd4c4fe63` 使用原封存的材料方案、实际 OKS 快照及 Citrine 原档，重新生成三段代码、两条试运行输入、两段提示、目录及本机回执共八份文件。八份文件与原准备包逐字节一致。Citrine 原档 SHA-256 为 `32603701bf9291cd525deee61e789a1c653c0932927dcec044c2947968cde7c5`。本轮未产生平台运行、拟合或计费用量。 [原材料对照和冻结输入](p3-matbench-source-decisions-20261122.md#agentarts-节点本机预检) · [Citrine 第三版原档](https://citrination.com/datasets/153092/version/3/file/548651)

## 试运行节点与原件

在同一目标草稿的输入输出中保留字符串类型，逐项选择上游引用。三个代码节点各提供 `main(args)`，返回 `{"result": "..."}`，内容是 JSON 字符串。两个模型节点系统提示取自 `prompts.json` 的对应字段，用户输入引用当次上游结果，输出须为可解析 JSON。

| 节点 | 说明 | 输入与输出 |
| --- | --- | --- |
| 开始 | 先使用 `shared-query.json` | `query: String` |
| 原件查询 | `lookup-node.py` | `query ← 开始.query`，输出 `result` |
| 第一轮决定 | `prompts.json` 的 `first` | 用户输入为查询 `result`，输出 JSON 文本 |
| 读证审计 | `audit-node.py` | `context ← 查询.result`，`decision_json ← 第一模型文本`，输出 `result` |
| 第二轮决定 | `prompts.json` 的 `second` | 用户输入为审计 `result`，输出 JSON 文本 |
| 结果校验 | `followup-node.py` | `previous ← 审计.result`，`decision_json ← 第二模型文本`，输出 `result` |
| 结束 | 指定回复 `{{result}}` | `result ← 结果校验.result` |

| 输入 | 本机节点实际结果 | 验收条件 |
| --- | --- | --- |
| `mb-steels-058` | 两条原档的 `Temperature` 均记录 1038 °C，定位为 `/248` 和 `/257` | 第二决定精确引用第一观察 `5d9d7d83d9ef5861a9b7716949cf5a4626baf666a1b98e63219db74e24d81d85`，保留试样身份和温度阶段待证 |
| `mb-steels-139` | 零匹配，第二轮等待，温度为 null | 只有一次来源动作，引用观察 `29c037daab2ce715fc45d33fbd3fe7619352ffaee61e6cfa66b6a1ebb36cd4b5`，第二轮不追加读取 |

本机使用预先固定的选择执行各节点代码。缺原件时强制读取、漏掉一半匹配记录和替换观察 ID 均被拒绝。另一个本机原生流程的首轮官方评分最大误差对应 `mb-steels-101`，原件字段为 816 °C。两个流程的样本和结果分别保存在各自证据链。 [当前原生评分和原件字段](p3-matbench-original-locator-20261123.md)

下一次实际运行前在中国站核对账户、区域、已有草稿与剩余用量。正例需要保留各节点原输入与原结果、两次模型决定与实测用量、最终运行状态和控制台标识。待补证分支有单独输入，使用时沿已核定额度。现有 GovInfo 的实际历史回执依原账保留。 [控制台核对方式](../../../.agent/skills/agentarts-china-builder/SKILL.md) · [官方工作流调试](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0051.html)

## 部署与回读边界

在真实的本机 Docker SDK 0.1.8 回执中，`platform_trace_verified` 和 `platform_connected` 均为 false。该 SDK 版本的 `RequestContext` 字段为 `request`、`request_id`、`session_id`。项目的 SDK 会话头用于本机状态命名。实际部署仍需验收受控入站身份、持久卷以及可在平台查到的 Trace。官方 ARM64 目标、本机 amd64 镜像和低代码工作流分别验收。 [SDK 部署说明](../../../agentarts/README.md) · [官方 SDK 接口](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_041.html) · [官方运行时及存储](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_031.html)

当前工作台有操作者供应的 GovInfo 型表格控制台摘录登记入口，绑定封存 CSV 和已声明数值字段。本机把真实旧 SDK 存储核对、其创建响应及本次材料节点结果分别送入该入口，三项均在写入前因 `INVALID_AGENTARTS_RECEIPT` 拒绝，测试数据库字节不变。两个已有导入回归测试通过。旧的一手 GovInfo 云端摘录文件未出现在本机可访问运行目录。本轮实际验证了本机回执的拒收边界。材料云端回执的接受路径与自动回流仍待验收。 [实际 GovInfo 历史回执说明](agentarts-oks-govinfo-20261122.md) · [登记入口](../../../scripts/import_agentarts_receipt.py)

复查已有 Docker 备选构建时，原封包及 Dockerfile 保持原字节。用原 wheelhouse 和已留存的离线构建文件复跑，六个依赖阶段均命中缓存，同一个本机 amd64 镜像 ID 为 `sha256:6d9fabe954eae04705fb985f3e043e3d66a396b9165a9e9d0936643e75adad55`。原 Dockerfile 网络构建的容器证书链错误记录仍可查。这次复核为缓存重建，原首次离线构建和 SDK 的三次实际运行另有独立回执。 [镜像和实际 SDK 恢复](p4-local-runtime-image-20261123.md)

材料本机节点执行可用下列命令复跑，两个输入目录指向已封存的真实结果。

```bash
PYTHONPATH=src python -B agentarts/build_matbench_source.py \
  --run "$FROZEN_MATERIAL_STUDY" --original "$CITRINE_ORIGINAL" --out "$MATERIAL_STAGE"
```

本次新生成的输入和节点位于 `/workspace/scratch/p4-agentarts-material-staging/nodes-current/`。可核对的工作流连接、原件、三个节点的输出和拒收结果位于 `verification/staging.json`，其 SHA-256 为 `c286fbe4e7a2b75d8e38327dd2359b965358e422ec7f1d7ea7d2fe947662550b`。
