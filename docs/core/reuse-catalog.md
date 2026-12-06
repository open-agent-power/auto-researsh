# Auto Research 开源复用、本地参考仓与核心论文清单（v1.1）

> **文档状态**：`Active Reference Catalog v1.1`（2026-12-06 修订）。贯彻**“行动必有出处、参考源码真拉到本地仓外看、结论交给 OKS 依据卡管理、绝对不把第三方仓库塞进本 Git 仓”**原则。

---

## 1. 仓外本地参考库拉取规范（`$AR_LIBRARY_DIR`）

所有外部源码与论文 PDF **严禁放进本 Git 仓**，请 A/B 线各自在仓库外部建立本地冷库目录（默认 `~/autoresearch-library/`，可用环境变量 `$AR_LIBRARY_DIR` 指定），使用 `git clone --depth 1` 按需浅克隆：

```bash
export AR_LIBRARY_DIR="${AR_LIBRARY_DIR:-$HOME/autoresearch-library}"
mkdir -p "$AR_LIBRARY_DIR/references" "$AR_LIBRARY_DIR/papers"
```

### 1.1 A / B 线必拉开源参考仓库（附许可证与具体拆解任务）

| 对接模块 | 开源项目 | 许可证 | 主看方 | 拉到本地后具体干什么（拒绝光看不改代码） |
| :--- | :--- | :--- | :--- | :--- |
| **可插拔底盘 & 执行手感** | [`All-Hands-AI/OpenHands`](https://github.com/All-Hands-AI/OpenHands) | `MIT` | **A + B** | 拆解其不可变事件流、工具返回值精简格式与报错提示手感，反哺 `aci` 与 `agentloop` |
| **Go OpenAI 工具调用封装** | [`cloudwego/eino`](https://github.com/cloudwego/eino) / [`google/adk-go`](https://github.com/google/adk-go) | `Apache-2.0` | **A 线** | 参考/按需引入其 `ChatModel`、Tool Call 流式拼接与错误重试封装，减少手搓协议 Bug |
| **容器沙盒与检查点** | [`dagger/container-use`](https://github.com/dagger/container-use) | `Apache-2.0` | **B 线** | 对照其 OCI 容器工作区挂载与命令检查点模式，优化 `internal/sandbox`（`WorkspaceExecutor`） |
| **SWE 意图澄清门禁** | [`github/spec-kit`](https://github.com/github/spec-kit) | `MIT` | **A 线主看** | 拆解其 `/clarify → /analyze → /converge` 显式门禁设计，用于设计极简反例澄清流程 |
| **SWE 增量活规格** | [`Fission-AI/OpenSpec`](https://github.com/Fission-AI/OpenSpec) | `MIT` | **A + B** | 借鉴其棕色地带（既有仓库）**Delta Specs（增量变更规格）**，支持多轮需求演进而不是静态一锤子文档 |
| **小样本程序/配方演化** | [`codelion/openevolve`](https://github.com/codelion/openevolve)<br>[`SakanaAI/ShinkaEvolve`](https://github.com/SakanaAI/ShinkaEvolve) | `Apache-2.0`<br>`Apache-2.0` | **A 线主看** | 拆解轻量可审计演化环（OpenEvolve）+ 智能父代采样与**新颖性拒绝去重**（ShinkaEvolve），直接落进 `evolve_recipe.py` |
| **提示词反思 & 经验抽取** | [`stanfordnlp/dspy`](https://github.com/stanfordnlp/dspy)<br>[`zorazrw/agent-workflow-memory`](https://github.com/zorazrw/agent-workflow-memory)<br>[`LeapLabTHU/ExpeL`](https://github.com/LeapLabTHU/ExpeL) | `MIT`<br>`Apache-2.0`<br>`Apache-2.0` | **A 线** | 支撑 `reflect_gepa_sim.py` / `evolve_recipe.py` 将成功/失败轨迹脱敏提炼为可跨任务迁移的 `OKS` 卡片 |
| **防污染评测与私有采题** | [`SWE-bench/SWE-smith`](https://github.com/SWE-bench/SWE-smith)<br>[`SWE-rebench/SWE-rebench-V2`](https://github.com/SWE-rebench/SWE-rebench-V2)<br>[`multi-swe-bench/multi-swe-bench`](https://github.com/multi-swe-bench/multi-swe-bench) | `MIT`<br>`CC-BY-4.0`<br>`Apache-2.0` | **B 线主看** | 从 `SWE-rebench`/`Multi-SWE-bench` 挑选截断日期后新鲜 Python/Go/TS 真题，用 `SWE-smith` 合成零污染 `fail2pass` 考题 |

---

## 2. 可直接复用的成熟底座组件（已确定选型，不再重造）

| 能力领域 | 选定组件 | 许可证 | 仓库内落点 |
| :--- | :--- | :--- | :--- |
| **纯 Go 原子存储** | [`modernc.org/sqlite`](https://pkg.go.dev/modernc.org/sqlite) | `BSD-3-Clause` | `internal/store`（零 CGO WAL 后端） |
| **本地/Colab 模型推理** | [`vllm-project/vllm`](https://github.com/vllm-project/vllm) | `Apache-2.0` | Colab A100+（OpenAI API + Prefix Cache） |
| **代码无状态静态检查** | `go vet` / `pyright --outputjson` / `tsc --noEmit`（常驻 LSP `gopls` 入 P2） | `MIT/BSD/Apache-2.0` | `internal/aci/diagnostics.go` |
| **隔离沙盒运行时** | 标准强化 Docker（`--network=none --read-only --user`，3 个共享基础镜像）；`gVisor (runsc)` 入 P2 | `Apache-2.0` | `internal/sandbox/` |
| **Web E2E 与统计** | `Playwright` / Python 统计（`eval_stats.py`） | `Apache-2.0 / MIT` | 垂类 2 裁判 & `internal/gate` |
| **P2 模型微调（>=100 passed 轨迹后）** | [`huggingface/trl`](https://github.com/huggingface/trl) + [`unslothai/unsloth`](https://github.com/unslothai/unsloth)（仅核心 Apache-2.0 库） | `Apache-2.0` | `workers/python/train_rft_lora.py` |

---

## 3. 核心论文与前沿范式清单（PDF 存 `$AR_LIBRARY_DIR/papers/`，结论入 `kb/oks/`）

每读透 1 组论文，必须在 `kb/oks/drafts/` 沉淀 1–2 张标准依据卡（`evidence_run_ids: ["paper:<slug>"]`），确保行动有科学依据：

| 主题 | 核心论文 / 资料 | 重点验证与吸收的机制 |
| :--- | :--- | :--- |
| **1. Harness 工程减法与“防牢笼”** | **DeepSeek Harness (`dsh`, 2026)** 架构分析 + Harness *Crutch-to-Cage* / *Fewer Tools* 工程实证 | “一切皆插件”底盘、砍掉 ~80% 边缘工具提升准确率、按模型能力动态放宽约束避免“拐杖变牢笼” |
| **2. 样本高效进化引擎** | **AlphaEvolve**（DeepMind, 2025）+ **ShinkaEvolve**（Sakana AI, ICLR 2026） | 从几千次试错压到 ~150 次试错的关键：智能父代采样、新颖性拒绝去重、评估器分级过滤 |
| **3. 自我改进与防膨胀** | **Darwin Gödel Machine (DGM)**（Sakana AI & UBC, 2025） | 利用经验档案驱动进化可显著拉高 SWE 成功率，但**必须施加奥卡姆复杂度剪枝**消除变异膨胀（Bloat）与 Goodhart 漏洞 |
| **4. 树搜索与混合验证** | **SWE-Search** | 多分支并行探索 + 硬测试信号与软 Critic 混合剪枝 |
| **5. 跨任务记忆与迁移** | **AWM** + **ExpeL** + **Google DeepMind SIM**（2026） | 抽离具体文件路径的通用工作流模板、正反对比洞察、按共性 Harness 故障聚类与跨模型复用 |

---

## 4. 受限或明确不拷贝的项目（License & 风险红线）

| 项目 | 许可证 / 风险 | 处置结论 |
| :--- | :--- | :--- |
| **DeepSeek Harness (`dsh`)** | 需逐一核验其开源仓及 `Cordis` 组件具体许可证条款 | **先核协议再决定只借鉴设计或引入，未核实前不直接拷贝源码** |
| [`charmbracelet/crush`](https://github.com/charmbracelet/crush) | **`FSL-1.1-MIT`**（非宽松开源，两年延迟转 MIT） | **仅作黑盒体验参考，严禁拷贝或衍生源码** |
| **Unsloth 可选 Studio/UI 组件** | **`AGPL-3.0`** | 仅使用核心 Apache-2.0 训练库，严禁引入 AGPL UI |
| 历史 G0 审计受限上游（见 `../archive/legacy-interdisciplinary/execution/g0/upstream/reuse-matrix.md`） | 如 `AI-Scientist` 受限条款、`karpathy/autoresearch` 缺许可文本 | 保持 `inspiration_only`，不拷贝源码进入产品树 |
