# 已保存来源选择的数字复核接口

安装包提供 `autoresearch.source_claim_verification.verify_saved_source_claim(project, artifact, receipt, source_bytes, *, binding, claim)`。它在已有来源动作上显式调用，按输入短语检查一个整数及时间单位。调用只读原证据，新增研究动作与来源取证次数均为 0。 [实现](../../../src/autoresearch/source_claim_verification.py)

## 调用合同

主机应从同一已认证项目加载当前状态或 Workbench 投影、已完成的 `research.source-selection` 动作原件、已登记的证据接收回执与原始来源字节。HTTP 调用方可用现有 `GET /api/project`、`GET /api/project/artifact/{action_id}`、`GET /api/project/evidence-receipt/{receipt_sha}.json` 和 `GET /api/project/evidence-source/{receipt_sha}/{source_id}`。主机在给出结果前再核对项目和快照，确保读取期间未变。原件来自主机的项目存储。 [既有读取入口](../../../src/autoresearch/project_workbench.py)

- `binding` 仅用于指定并核验已存在的原动作、回执与选择。字段为 `project_id`、`snapshot_ref`、`action_id`、`receipt_snapshot_sha256`、`source_id`、`source_sha256`、`selection_id`、`locator` 和 `exact_text_sha256`。它可以来自调用者，服务端应始终与其自行加载的原件比较。`locator` 使用原登记的 `text_lines` 行号或行号范围。
- `claim` 的必填字段为 `proposal`、`conditions` 和 `claim_anchors`。`proposal` 传入数组，例如 `[8, "hour"]`。显式条件与结论短语位于同一物理行的同一句。可用 `after_quantity` 补充紧随数字和单位的原文词组，以区分同句其他候选。
- 复核按项目快照、动作请求哈希、动作原件哈希、回执身份及哈希、来源 SHA-256、选择定位和完全一致的重新提取逐层绑定。错误的选择或未知动作进入 `waiting`。复核不会为缺失原件自动发起读取。
- 唯一匹配返回 `supported` 或 `rejected`，同时保留原文短语、选择内及来源内的字符区间。`quantity_matches_proposal` 只表示字面数字一致。多处同值仍进入 `waiting`，不给区间。有效改写未匹配、动作未知、身份漂移、超过八个候选、发现小数或范围片段均等待。

产品展示时应连同 `literal_phrase_match_only` 呈现结果。短语的前提、作用域、例外及否定是否完整，仍由独立科学或领域审定确认。这一接口只处理已保存且可重新精确提取的纯文本行选择。 [字段与错例](../../../tests/test_source_claim_verification.py)

本机可写工作台开放 `POST /api/local-workbench/verify-source-claim`，沿用同源请求与 CSRF。正文最多 8 KiB，包含 `project_id`、`snapshot_ref`、`action_id`、`selection_id` 和 `claim`。主机从完成回执重建其余绑定，加载词面前后核对同一项目及快照。请求不记入研究动作或来源额度。

在「研究推进」展开「开展下一步」和「补充资料与选区」，打开「核对已读原文中的期限」。390×844 的浏览器已用真实保存的 FMLA 原文验证三个请求。40 小时被驳回，8 小时匹配到同一句的 `eight hours`，合理改写等待字面条件。刷新前后的项目快照及预算一致。 [两条原始法规选区](p3-workbench-condition-claim-20261123.md)

## 复跑

沿用两段固定 FMLA 原件，通过 Workbench 的原生注册和来源配方执行。新增的证据回执 GET 与其他三个读取端点共同形成可保存包。用相同根目录在另一进程重启，再重放五条写请求和复核，确认预算、快照及字节一致。命令与输入见先前 [Workbench 控制实验](p3-workbench-condition-claim-20261123.md)。

本轮新项目实跑和另一个进程重放均通过，盘点使用 1 次、来源取证使用 1 次、模型及外部请求为 0。独立安装生成的 wheel 后，五项原生回执复核结果一致，早先原型的五项已保存回执也通过。相关回归 15 项通过。此次云运行保存在忽略目录 `runs/workbench-installed-claim/`，其中 `readback/verification.json` 的 SHA-256 为 `79214c18247dc63028893d095dbc1b281728daf2819f487e8977c6c079e2737c`。
