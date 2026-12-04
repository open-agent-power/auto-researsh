# mini-SWE-agent A1 选型记录

在 Windows 上使用官方 [mini-SWE-agent v2.4.6](https://github.com/SWE-agent/mini-swe-agent/releases/tag/v2.4.6) 的 Python 接口和百炼 Qwen Plus。交互 CLI 需要当前执行环境缺少的 Windows 控制台，因此本轮使用官方 DefaultAgent，以及面向合成试题的受限工作区适配器。

| 检查 | 结果 |
|---|---|
| 缺陷复现 | 补丁前 3 项公开测试失败 |
| 模型产物 | 6 个实际工具动作，补丁只更改 temperature.py |
| 路径锁 | 修改 test_temperature.py 的探针被拒绝 |
| 补丁重放 | 在同一基础提交的新克隆中应用补丁，3 项公开测试通过 |
| 模型用量 | 8 次请求，输入 4130、输出 227 Token，按公开牌价估算 USD 0.000540 |
| 预算配置 | 10 次请求、每次最多 500 输出 Token、累计估算费用达到 USD 0.01 后停止发起下一次请求 |

本地运行工件在 `runs/mini-swe-agent-a1-20261126/smoke-01/`，包括补丁、JSONL 轨迹、溯源收据和测试输出。

## 选型结论

在主线 A 的自建 Harness 中优先复用三个机制：逐动作记下提议和执行结果、为工具错误保留可追查的反馈、按步数和开销约束循环。字段映射保留上游原始轨迹和项目 JSONL，便于逐步对账。Qwen Plus 本轮使用服务别名。正式配对对照需要固定模型快照，CP0 的独立裁判联调仍依赖正式任务和裁判工件。

[上游执行循环](https://raw.githubusercontent.com/SWE-agent/mini-swe-agent/v2.4.6/src/minisweagent/agents/default.py) · [轨迹格式](https://mini-swe-agent.com/latest/usage/output_files/)

## 复现

从仓库根目录运行 [试跑脚本](../../scripts/run_mini_swe_smoke.py)。脚本从当前进程读取 DashScope 凭证，每次使用新的输出目录。

```powershell
$env:MSWEA_GLOBAL_CONFIG_DIR = Join-Path (Get-Location).Path 'runs/mini-swe-agent-a1-20261126/local-config'
$env:MSWEA_SILENT_STARTUP = '1'
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$env:LITELLM_TELEMETRY = 'False'
uv run --no-project --index-url https://pypi.org/simple/ --with 'mini-swe-agent==2.4.6' python scripts/run_mini_swe_smoke.py --project . --out runs/mini-swe-agent-a1-20261126/smoke-replay
```

## 首个公开维护任务

`R-SWE-02-DEFECT-REPAIR` 首题采用 `more-itertools 10.8.0` 的 `exactly_n` 负计数缺陷。准备脚本校验 PyPI 源码包 SHA-256、加入公开回归测试，并生成固定的本地基线提交 `9c5c8676c4a16238af48c494cf66a6a4e4fc5286`。运行时配方固定 `qwen-plus-2025-07-14` 和 `temperature=0`。 [发布源码](https://pypi.org/project/more-itertools/10.8.0/) · [上游修复记录](https://more-itertools.readthedocs.io/en/v11.0.0/versions.html) · [模型规格与牌价](https://www.alibabacloud.com/help/zh/model-studio/qwen-plus)

继续使用 `mini-SWE-agent v2.4.6` 的 `DefaultAgent`，因为它已提供工具调用循环、格式错误反馈和原始轨迹。外层直接注册读取、搜索、精确替换、运行公开测试四个函数并接管预算和补丁导出。首次尝试使用通用 Bash 工具描述，模型的普通 shell 指令被拒绝，运行在 24 次请求后停止。改用原生函数后，模型生成了可复放的补丁。

- 路径锁以 `task_input.json` 的 `owned_paths` 为准。本题只允许改 `more_itertools/more.py`。模型只能启动预设的公开测试命令，导出时会再次核对 Git 中的改动和新文件。
- 每次请求前按所选模型的输入上限、配置的输出上限和北京非思考牌价预留费用，收到 Token 用量后结算。费用上限为 USD 0.50，模型请求和工具动作分别最多 24 次。费用记录来自模型用量和公开牌价。
- 首次通过记录位于 `runs/cp0-more-itertools-20261126-02/`。基线发现 862 项测试，其中 1 项报错、6 项跳过。干净检出重放后 856 项通过、6 项跳过。首次通过使用 5 次请求，费用估算 USD 0.000799。最终版本在 `runs/cp0-more-itertools-20261126-03/` 重跑通过，使用 5 次请求，费用估算 USD 0.000624。

从仓库根目录运行以下命令，使用一个新的 `runs/` 目录。公开测试在受限环境变量的子进程中执行，运行器接收预先批准的本地可信任务。这里的重放使用公开测试，独立裁判仍由评测线联调。

```powershell
python scripts/prepare_first_repair.py --out runs/cp0-more-itertools-replay
uv run --no-project --with-editable '.[harness]' python -m autoresearch.harness.run_task --run-dir runs/cp0-more-itertools-replay
```

三件套是 `solution.patch`、`trace.jsonl` 和 `lineage_receipt.json`，同时保留 `mini.traj.json` 便于核对上游轨迹。`DASH_SCOPE_API_KEY` 和 `DASHSCOPE_API_KEY` 均可用于读取当前进程已配置的百炼凭证。

## PLAN 与派发交接

- B 线准备的 `task_input.json` 需要提供 `task_id`、`description`、可信本地 Git 仓的 `repo_path`、完整的 `base_commit`、候选 `owned_paths` 和 `public_test_cmd` 参数数组。相对 `repo_path` 以运行目录为基准。命令中的 `{python}` 使用运行器的解释器。`resolved_recipe.json` 继续按 v0.4 Schema 校验。
- `PLAN` 只开放 `read_file`、`search_code`，以及提交计划的 `submit_plan`。审批只允许从任务已批准的路径中选择。运行器先写 `plan.json` 与待验收的 `dispatch_contracts.jsonl`，再创建只允许写入这些冻结路径的 `BUILD` 环境。两阶段共用同一份预算。
- 公开测试和干净检出重放通过后，A 线在派发记录里登记结果，并把计划、派发记录和补丁的 SHA-256 写入溯源收据。B 线用同一 `base_commit` 和 `solution.patch` 完成独立判分，写入 `task_trial.json`。
- 本次云端复跑在 `PLAN` 阶段收到百炼的 `Arrearage`。本地测试通过模拟响应验证阶段权限、派发顺序、补丁导出和重放。前一轮真实模型产物仍保留在 `runs/cp0-more-itertools-20261126-03/`。
