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

从仓库根目录运行 [试跑脚本](../scripts/run_mini_swe_smoke.py)。脚本从当前进程读取 DashScope 凭证，每次使用新的输出目录。

```powershell
$env:MSWEA_GLOBAL_CONFIG_DIR = Join-Path (Get-Location).Path 'runs/mini-swe-agent-a1-20261126/local-config'
$env:MSWEA_SILENT_STARTUP = '1'
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$env:LITELLM_TELEMETRY = 'False'
uv run --no-project --index-url https://pypi.org/simple/ --with 'mini-swe-agent==2.4.6' python scripts/run_mini_swe_smoke.py --project . --out runs/mini-swe-agent-a1-20261126/smoke-replay
```
