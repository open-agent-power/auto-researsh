# Workbench 同一段落内的数字复核

2026-11-23，在独立的本机工作台从原生配方完成一次盘点和一次来源取证。随后，显式的条件短语和结论短语在同一份取证回执上区分了“最多工作 40 小时”和“使用 8 小时 FMLA 休假”。这是 [FMLA 范围评测](govinfo-fmla-condition-claim-20261123.md) 之后冻结的两个新段落，使用相同的 2025 年度存档。 [运行前冻结的请求、标签和原档摘要](../../../examples/research-designs/govinfo-workbench-condition-claim-controls.json) · [GovInfo 原件 XML](https://www.govinfo.gov/bulkdata/CFR/2025/title-29/CFR-2025-title29-vol3.xml)

| 请求 | 复核结果 | 可回点的原文 |
| --- | --- | --- |
| 强制加班例子，把 40 小时作休假时数 | 驳回 | § 825.205(c) `eight hours`，段落 `[606, 617)` |
| 同一例子，把 8 小时作休假时数 | 支持 | 同一段落及位置 |
| 将正常需要工作 48 小时改成语义一致的改写 | 等待，字面条件未命中 | — |
| 按其他类型休假记账的例子，两处都出现一小时 | 等待引用消歧。数值一致，两处都符合所给短语 | — |
| 明确限定员工迟到数分钟的例子 | 支持 | § 825.205(a)(1) `one hour`，段落 `[2063, 2071)` |

偏移为规范化段落的 Unicode 字符，以零为起点，结束位置不含在内。工具同时记录了已注册原文文件的绝对字符偏移。源文件由固定 XML 中的完整 § 825.205 规范化生成，两项段落选择都在同一个原生 `research.source-selection` 动作中取证。两项源段落各有 4 和 5 个可解析数字。另用同一节中有 9 个候选的段落检查了上限，超过 8 个即等待。 [冻结的数字候选实现](../../../scripts/score_govinfo_condition_claim.py)

## 接入 Workbench 的边界

本机工具可以从 `GET /api/project` 获得项目、快照及已完成的来源动作，从 `GET /api/project/artifact/{action_id}` 取出完整观察，从 `GET /api/project/evidence-source/{receipt_sha}/{source_id}` 取得已注册的原始文件。知识搜索片段适合发现候选。这个原型使用三个完整读回结果核对项目与动作身份、回执、来源 SHA-256、选择身份、行定位及完整观察摘要，再在该文本内匹配。它在错误项目、快照、动作、选择、来源摘要、行定位、完整文字摘要或来源字节的 8 项对照中均等待。改变动作原件中的执行代码身份也触发摘要校验。 [Workbench HTTP 路由](../../../src/autoresearch/project_workbench.py) · [离线复核器](../../../scripts/verify_workbench_condition_claim.py)

匹配要求条件和结论短语同在一个句子，可以指定数字后紧接的短语。唯一命中才返回位置。同值多处仍等待给出位置，另行保留数字一致这个有限信号。原型只验证字面选择。短语中的前提、例外、否定和上下文是否充分，需要独立审定。超出整数加单位的解析形式仍需人工处理。

若接入现有流程，可以让用户显式触发只读复核来消费已完成动作，在动作和来源上显示结果。项目、快照、动作与来源身份必须从可信的当前项目回执绑定，条件和结论短语作为显式输入，前后快照核对一致后才提供位置。`waiting` 要保留原问题，并说明需要补哪项原文或区分条件。现有 `extraction_only_not_scientific_approval`、来源额度、选择器默认值和项目科学状态保持原合同。此次改动限于离线脚本、冻结示例与本报告。

## 复跑和续接

以下实验用独立工作台目录，不需要外部 HTTP、付费 API 或模型。准备与冻结示例摘要完全相同的本地 GovInfo XML，在一个终端启动本机服务，然后在另一个终端运行验证。

```bash
python -B scripts/serve_local_workbench.py --root runs/workbench-condition-claim/native --port 18844 --enable-local-actions
python -B scripts/run_workbench_condition_claim_controls.py run \
  --xml "$CFR_XML" --output runs/workbench-condition-claim/readback --port 18844
```

关闭本机服务后，用同一个 `--root` 在新端口 `18845` 启动，使用同一 `--output` 和 XML 执行 `replay`。已保存的五个写请求返回原结果与 `replayed: true`，三个读取端点仍可取回同一份快照、动作和来源。每次只读复核新增来源动作均为 0，最终账本为盘点 1/1、来源 1/8、本轮模型请求 0。复跑后项目与预算字段一致。

本次云运行的仓内忽略目录为 `runs/workbench-condition-claim/`。`readback/verification.json` 的 SHA-256 为 `efbd10149b8c93a4f8be66d735a4c1b68be20779146ca3db4dd37f43e08fa108`，同目录有原始请求、动作原件、逐案位置与原文捕获件。验证控制由同一审阅者设计并运行。 [可复跑控制脚本](../../../scripts/run_workbench_condition_claim_controls.py)
