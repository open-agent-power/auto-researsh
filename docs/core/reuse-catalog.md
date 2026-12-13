# Auto Research 开源复用、前沿标杆与参考清单（v2.0 封版）

> **文档状态**：`Active Reference Catalog v2.0`（2026-12-13 封版）。贯彻**“外部事实走实时权威源、本地参考源码浅克隆到仓外 `$AR_LIBRARY_DIR`、结论沉淀为轻指针资产卡、绝不把第三方源码塞进本 Git 仓”**原则。

---

## 1. 2025–2026 自动化运维、评测与知识防腐核心标杆（v2.0 新增重点）

| 能力维度 | 标杆项目 / 工程范式 | 核心机制 | 我们直接吸收什么 |
| :--- | :--- | :--- | :--- |
| **自动运维编排** | **OpenAI Symphony** | `Poll → Dispatch → Resolve → Land` 守护进程 + `WORKFLOW.md` + Proof-of-Work 交付契约 | 独立 Worktree 派发 + 必须携带构建/测试/变更证据包才允许 Land PR |
| **仓库自主维护** | **GitHub Agentic Workflows (`gh-aw` / Repo Assist)** | Markdown 运维策略 + GitHub Actions + **Safe Outputs 权限隔离**（只读沙盒推理，受限作业筛查后落盘） | 低风险 L1 维护（Issue 分诊去重、CI 排查、过期档案清理）直接跑在 GitHub 原生流 |
| **生产反馈闭环** | **Sentry Seer + Autofix** | 串联分布式 Trace/面包屑做根因定位 → 自动修复 PR + 外部伪造异常投毒筛查 | 把线上报错与真实体验异常转成高信噪比工单，严防噪音反馈驱使乱改 |
| **防作弊体验验证** | **StrongDM Software Factory** | 仓库外不可见 **Holdout Scenarios** + 外部依赖仿真（DTU）+ 多步交互 **Satisfaction 满意度** | 仓外隐藏端到端用户场景防 Reward Hacking，结合轨迹满意度检验真实意图 |
| **Agent 评测工程** | **Anthropic《Demystifying Evals for AI Agents》** + **Promptfoo** / **Inspect AI** / **Braintrust** | Code + Model + Human 三层裁判；Capability vs Regression 双集；`pass@k` vs `pass^k`；Production-to-Eval 回路 | 运维主路径卡 **`pass^k`**；每次真实翻车一键固化为永久 Regression 用例；CI 卡口参考 Promptfoo，多轮轨迹参考 Inspect AI |
| **视觉证据交付** | **Playwright CLI / MCP Visual Proof-of-Work** | 在 CI 沙盒运行 Playwright 捕获改造前后全页截图/关键帧，通过 `github-script` 直接发 PR 评论证据卡 | **起步零空壳面板**：用 GitHub PR 原生视觉证据卡 + 九宫格拼图承接人工 1 分钟终审 |
| **复利档案除腐** | **EveryInc `Compound Engineering`** + **Code-Anchored Staleness** | `Plan → Work → Review → Compound` + **`/ce-compound-refresh`**；经验卡绑定 `code_anchors` 路径，PR 改锚定文件即触发漂移核验 | 放弃易误杀的复杂多卡自动扣分，改用「代码锚点死链自动标 `stale` + 人工打回显式勾选」 |
| **强模型极简快车道** | **Microsoft *Freehand*** + **Codex / Claude Code Harness 极简实证** | 过度脚手架带来 Token 拖累与 Prompt Drag；强模型配合极简上下文与条件分流通过率更高 | 确立 **L1 短路快车道** 与 **AX/UX/DX 上下文分离** |
| **实时 API 真值源** | **Context7** / 官方 Docs MCP / GitHub Code Search | 实时按版本检索框架官方文档与源码 | 第 1 步接入的外部实时源，彻底消灭本地抄写的过期 API 教程 |

---

## 2. 仓外本地参考库拉取规范（`$AR_LIBRARY_DIR`）

所有外部源码与论文 PDF **严禁放进本 Git 仓**，按需浅克隆至仓库外部目录（默认 `~/autoresearch-library/`）：

```bash
export AR_LIBRARY_DIR="${AR_LIBRARY_DIR:-$HOME/autoresearch-library}"
mkdir -p "$AR_LIBRARY_DIR/references" "$AR_LIBRARY_DIR/papers"
```

### 2.1 A / B 线按需拆解的开源参考仓（均核验宽松协议）

| 对接模块 | 开源项目 | 许可证 | 主看方 | 拆解目标 |
| :--- | :--- | :--- | :--- | :--- |
| **需求澄清与活规格** | [`github/spec-kit`](https://github.com/github/spec-kit) / [`Fission-AI/OpenSpec`](https://github.com/Fission-AI/OpenSpec) | `MIT` | **A + B** | `/clarify` 显式门禁与棕色地带增量 `Delta Specs` |
| **复利工程与档案刷新** | [`EveryInc/compound-engineering-plugin`](https://github.com/EveryInc/compound-engineering-plugin) | 核对上游许可 | **A + B** | `/ce-compound` 沉淀格式与 `/ce-compound-refresh` 过期扫描思路 |
| **CI 评测卡口与轨迹审阅** | [`promptfoo/promptfoo`](https://github.com/promptfoo/promptfoo) / [`UKGovernmentBEIS/inspect_ai`](https://github.com/UKGovernmentBEIS/inspect_ai) | `MIT` / `MIT` | **B 线主看** | YAML 回归门禁与多轮 Agent 轨迹/工具错误审阅 |
| **小样本配方演化** | [`codelion/openevolve`](https://github.com/codelion/openevolve) / [`SakanaAI/ShinkaEvolve`](https://github.com/SakanaAI/ShinkaEvolve) / [`stanfordnlp/dspy`](https://github.com/stanfordnlp/dspy) | `Apache-2.0` / `MIT` | **A 线主看** | 轻量演化环、新颖性拒绝去重与 GEPA 反思（支撑 `evolve_recipe.py`） |
| **容器沙盒与防污染采题** | [`dagger/container-use`](https://github.com/dagger/container-use) / [`SWE-bench/SWE-smith`](https://github.com/SWE-bench/SWE-smith) / [`multi-swe-bench/multi-swe-bench`](https://github.com/multi-swe-bench/multi-swe-bench) | `Apache-2.0` / `MIT` | **B 线主看** | 强化隔离沙盒与防污染 `fail2pass` 考题构建 |
| **经验迁移参考** | [`zorazrw/agent-workflow-memory`](https://github.com/zorazrw/agent-workflow-memory) / [`LeapLabTHU/ExpeL`](https://github.com/LeapLabTHU/ExpeL) | `Apache-2.0` | **A + B** | 跨任务工作流模板抽取与正反经验对比 |

---

## 3. 本仓与试验田已确定复用的成熟底座组件

| 能力领域 | 选定组件 | 许可证 | 落点 |
| :--- | :--- | :--- | :--- |
| **纯 Go 原子存储** | [`modernc.org/sqlite`](https://pkg.go.dev/modernc.org/sqlite) | `BSD-3-Clause` | `internal/store`（零 CGO WAL 账本） |
| **本地/Colab 模型推理** | [`vllm-project/vllm`](https://github.com/vllm-project/vllm) | `Apache-2.0` | Colab A100+（OpenAI API + Prefix Cache，配合 Gemini 兜底） |
| **代码无状态静态检查** | `go vet` / `pyright --outputjson` / `tsc --noEmit` + `ar check-boundaries` | `MIT/BSD/Apache-2.0` | L1 确定性物理与边界门禁 |
| **隔离沙盒运行时** | 标准强化 Docker（`--network=none --read-only --user`，3 个共享基础镜像） | `Apache-2.0` | `internal/sandbox/` + `docker/*.Dockerfile` |
| **Web E2E 与统计检验** | `Playwright` / Python `eval_stats.py`（McNemar / Bootstrap） | `Apache-2.0 / MIT` | L3 体验截帧验证 & `internal/gate` |
| **轻知识库引擎** | Open Knowledge Studio (`oks` CLI + FTS5 + `sync_oks.py`) | 团队自有/内部 | 垂类资产库召回、生命周期与死链检腐 |

---

## 4. 受限或明确不拷贝的项目（License & 风险红线）

| 项目 | 许可证 / 风险 | 处置结论 |
| :--- | :--- | :--- |
| **DeepSeek Harness (`dsh`)** | 需逐一核验其开源仓及 `Cordis` 组件具体许可证条款 | **未核实前不直接拷贝源码，仅借鉴架构思路** |
| [`charmbracelet/crush`](https://github.com/charmbracelet/crush) | **`FSL-1.1-MIT`**（非宽松开源，两年延迟转 MIT） | **仅作黑盒体验参考，严禁拷贝或衍生源码** |
| **Unsloth 可选 Studio/UI 组件** | **`AGPL-3.0`** | 远期若用仅限核心 Apache-2.0 库，严禁引入 AGPL UI |
| 历史 G0 审计受限上游（见 `../archive/legacy-interdisciplinary/execution/g0/upstream/reuse-matrix.md`） | 如 `AI-Scientist` 受限条款、`karpathy/autoresearch` 缺许可文本 | 保持 `inspiration_only`，绝不拷贝源码进入产品树 |
