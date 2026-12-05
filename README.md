# Auto Research — 软件工程全生命周期无头引擎（SWE Lifecycle）

构建**无头、受控、可独立盲审复验的软件工程研究与交付引擎**：将软件工程全生命周期（需求澄清 → 规划 → 派发 → 实现 → 验证修复 → 经验沉淀）沉淀为可版本化、可量化调参的 **Research Recipe（研究配方）**，通过物理隔离独立裁判与四维帕累托裁决积累穿越模型换代的工程复利。

## 分支与协同入口

- **唯一开发远端分支**：`origin/swe-lifecycle`（检出命令：`git checkout swe-lifecycle`，严禁向旧平台 `main` 分支提交或推送）
- **飞书协同主文档（周期阶段汇报与注意力交接）**：[Auto Research — 软件工程全生命周期主文档](https://bcntk7dgswe2.feishu.cn/docx/SvkSdqSuNomEtyxzq27ccxLPnsd)（`SvkSdqSuNomEtyxzq27ccxLPnsd`）
- **仓库正式文档入口**：[docs/swe/README.md](docs/swe/README.md)
  - [产品需求文档（PRD）](docs/swe/PRD.md)
  - [技术规格说明书（SPEC）](docs/swe/SPEC.md)
  - [周期任务清单与分层单测矩阵（TASKS_AND_TESTS）](docs/swe/TASKS_AND_TESTS.md)
  - [CP0 首题选型与运行证据](docs/swe/mini-swe-agent-a1.md)

## 快速验证与门禁检查

```powershell
# 1. 架构单向依赖防火墙与 8 份 v0.4 冻结契约校验
python scripts/check_imports.py
python scripts/validate_contracts.py --schemas-only

# 2. 隔离环境运行全部 54 项软工与契约单元测试
uv run --no-project --with-editable ".[dev,harness]" pytest -q --strict-markers tests/swe tests/test_check_imports.py tests/test_contracts.py tests/test_harness_tools.py tests/test_harness_budget.py tests/test_harness_stages.py tests/test_prepare_first_repair.py
```

## 目录结构

```text
contracts/               # 8 份冻结 v0.4 JSON Schema 公共契约
docs/swe/                # PRD、SPEC、周期任务台账、可编辑 SVG 架构图与参考归档
eval_packs/              # 公开题包目录 catalog.yaml、smoke 基线与外置治理门槛 governance.yaml
recipes/swe/             # 软件工程研究配方（R-SWE-02-DEFECT-REPAIR 等）
scripts/                 # 依赖防火墙、契约校验、首题准备与 Colab vLLM 部署脚本
src/autoresearch/
  ├── core/              # 配方冻结引擎、SQLite 原子账本与能力路由
  ├── knowledge/         # OKS 双库隔离桥接与经验候选提炼
  ├── harness/           # 受控四态执行底座、多后端 Provider、4 原子工具与硬门禁
  └── evals/             # 题包加载（Group Split 防泄漏）、物理隔离沙盒裁判与四维批裁决
tests/                   # 契约红线与软工引擎分层单元测试（L0–L3）
```
