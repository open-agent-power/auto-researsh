# W04 · Agent Laboratory 规划与证据接续

Agent Laboratory 固定在 `d9017d90e329112d2a80b7712f37ee9094d2cd27`，代码为 MIT。核对上游 `MATH_agentlab.yaml`、配置读取、角色提示和计划阶段。以源码原定义调用 `parse_yaml`、`LaboratoryWorkflow.plan_formulation`、角色的 `inference` 与原命令解析。隔离适配只加载此次调用所需的原定义，模型传输接本机 Ollama。上游 MATH500 全流程仍是独立验收项。 [配置](https://github.com/SamuelSchmidgall/AgentLaboratory/blob/d9017d90e329112d2a80b7712f37ee9094d2cd27/experiment_configs/MATH_agentlab.yaml) · [代码](https://github.com/SamuelSchmidgall/AgentLaboratory/blob/d9017d90e329112d2a80b7712f37ee9094d2cd27/ai_lab_repo.py)

## 实际规划

问题取自已运行的 data-to-paper 回链。逐条源证表明，“边记录数”与“不同有向对数”恰好同为 13,289。草稿把边记录锚点 `graph1a` 用在不同有向对上。两臂使用同一问题和引用数字。一臂提供正确量名及 `graph2a`，另一臂不提供它。分别允许一次受约束的后续行动。 [原始引用错例](w04-data-to-paper-social-network-20261122.md)

第一次实际请求在 Ollama 分配缓存时失败。缩小上下文后，三个自由文本响应均在 80 输出 Tokens 截断，原阶段未收到有效命令。随后按有限动作集合返回 JSON，再把真实返回的选项交给原 `PLAN` 解析。正式两臂各得到一条本机模型回复，共 1,327 输入和 25 输出 Tokens。模型为 `qwen3:4b`，实际摘要为 `359d7dd4bcda…`。失败和结构化两次试验均保留。云模型调用为零。

| 条件 | 原模型选项 | 依证据接续 | 实际动作 |
| --- | --- | --- | --- |
| 正确出处可用 | RECOUNT | CHECK_QUANTITY | 读真实 LaTeX 出处，核对相同数值分别属于两个量。记录草稿引用错项，一次读取核对 |
| 正确出处被留出 | RECOUNT | WAIT_FOR_TARGET | 登记缺 `graph2a`，零次追加检查 |

原规划选择两例均错。接续条件由输入中是否存在“不同有向对”的授权目标决定。留出情境无需重算源图，有出处时核原始目标实际标注的量。回放原始模型回复执行同一计划阶段，得到同一计划和接续结果。重放不调用模型。这个切片验证了有输入门槛时可以保留模型错误并接续，通用规划收益仍待独立任务验证。

## 工作台和复跑

两阶段回执已在同一工作台项目 `project-e61421f24ac84199a38e9d1b0ef0797a` 登记和读取。报告保存原模型重数建议、拒绝原因、实际读取及缺件状态。七个请求在另一进程重放时快照一致。LaTeX 源按文本附件登记，原字节保留。报告位于 `runs/agent-laboratory-reference-plan-20261122/workbench/reports/41e93a3fff7d74b59bac7df9b2061f2161ffd1404a7de807871154d7947af614/`。

~~~powershell
$r = 'runs/agent-laboratory-reference-plan-20261122'
$up = '../../references/auto-research/01-general-research/AgentLaboratory/code'
$trace = 'runs/data-to-paper-social-network-20261122/trace-v4'
.venv/Scripts/python.exe -B scripts/run_agent_laboratory_reference_plan.py --upstream $up --source "$trace/trace-summary.json" --output "$r/evidence-new" --replay-from "$r/live-v4" --continue-from-evidence
.venv/Scripts/python.exe -B scripts/register_reference_trace_workbench.py --trace $trace --plan "$r/evidence-new" --root "$r/workbench-new"
~~~
