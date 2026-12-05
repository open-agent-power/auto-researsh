# Auto Research 开源复用与参考调研清单（v1.0）

> **文档状态**：`Active Reference Catalog v1.0`（2026-12-05）。遵循**“尽量减少重复造轮子，把火力集中在创新核心”**原则，严格区分**可直接复用（Direct Reuse）**、**架构借鉴（Reference Only）**与**受限/禁直接拷贝（Restricted）**三类外部项目。所有条目均核对公开许可证，未把第三方源码直接拷贝进仓库。

---

## 1. 可直接复用的成熟轮子（Direct Reuse / Wrap）

以下项目均为宽松开源许可（MIT / Apache-2.0 / BSD-3），优先通过包管理、容器或标准协议直接集成，绝不重复造轮子：

| 层级 | 开源项目 | 许可证 | 复用方式 | 为什么直接用它 |
| :--- | :--- | :--- | :--- | :--- |
| **纯 Go 原子存储** | [`modernc.org/sqlite`](https://pkg.go.dev/modernc.org/sqlite) | BSD-3-Clause（SQLite 本体 Public Domain） | Go 依赖引入，封装于 `internal/store` | 零 CGO 纯 Go 编译，单二进制跨 Linux/Windows/macOS，彻底告别 `fcntl` 与 C 工具链依赖 |
| **Go JSON Schema 校验** | [`santhosh-tekuri/jsonschema`](https://github.com/santhosh-tekuri/jsonschema) | Apache-2.0 | Go 依赖引入，封装于 `internal/contracts` | 完整支持 JSON Schema Draft 2020-12，与 Python `jsonschema` 口径一致 |
| **Go MCP 协议层** | [`mark3labs/mcp-go`](https://github.com/mark3labs/mcp-go) | MIT | Go 依赖引入，暴露 `internal/aci` 工具网关 | 用标准 MCP 暴露 Go 路径锁、LSP 诊断和受控工具，Python/Go Agent 均可即插即用 |
| **Go Agent 编排参考/可选底座** | [`cloudwego/eino`](https://github.com/cloudwego/eino) / [`google/adk-go`](https://github.com/google/adk-go) | Apache-2.0 | 按需引入组件（`ChatModel` / `Tool` / Session） | 未来把内环循环或蜂群编排完全收归 Go 时直接借用成熟抽象，不必手写 Provider 协议 |
| **Tier 2 容器内核隔离** | [`google/gvisor`](https://github.com/google/gvisor)（`runsc`）+ Rootless Docker | Apache-2.0 | 宿主机运行时配置，`internal/sandbox` 调度 | 用户态内核拦截系统调用，不需要裸金属 KVM，普通 Linux 云机即可跑高安全隔离 |
| **容器沙盒 MCP 集成参考** | [`dagger/container-use`](https://github.com/dagger/container-use) | Apache-2.0 | 直接集成或复用其容器检查点/MCP 协议模式 | 专为 Coding Agent 设计的隔离 OCI 容器与状态检查点工具 |
| **代码静态理解与诊断** | `Tree-sitter` + `gopls` / `pyright` / `tsc --noEmit` | MIT / BSD / Apache-2.0 | 挂入 Go `internal/aci` 编辑后自动诊断钩子 | 0.5 秒内提供符号表与类型报错，大幅降低纯 `grep` 盲改幻觉 |
| **本地/Colab 模型推理** | [`vllm-project/vllm`](https://github.com/vllm-project/vllm) | Apache-2.0 | 部署于 Google Ultra / Colab A100+ | 原生 OpenAI 兼容端点 + Automatic Prefix Caching，高并发吞吐拉满 |
| **RFT LoRA / GRPO 训练** | [`huggingface/trl`](https://github.com/huggingface/trl) + [`unslothai/unsloth`](https://github.com/unslothai/unsloth)（仅核心库） | Apache-2.0（注意：仅用 Unsloth 核心 Apache-2.0 包，不引入 AGPL-3.0 的可选 UI） | 封装于 `workers/python/train_rft_lora.py` | 单卡 A100 40GB 直接跑 Qwen2.5-Coder-7B/14B LoRA 与 7B GRPO，显存优化成熟 |
| **提示词与帕累托优化** | [`stanfordnlp/dspy`](https://github.com/stanfordnlp/dspy)（含 GEPA 范式） | MIT | 封装于 `workers/python/reflect_gepa_sim.py` | 20–100 条样本即可做反思式帕累托优化，省去昂贵网格搜索 |
| **Web E2E 裁判（垂类 2）** | `Playwright` + 现有 `frontend/`（AntV X6） | Apache-2.0 / MIT | 垂类 2 裁判脚本与 TS 工作台复用 | 无头浏览器断言 + 截图证据，现成可用 |

---

## 2. 重点架构参考项目（Reference Only · 借鉴设计，不直接照搬整库）

以下项目在特定机制上处于前沿，作为我们自研创新模块的设计对标与参考：

| 项目 / 论文 | 许可证 / 来源 | 重点借鉴什么 | 为什么不直接整库照搬 |
| :--- | :--- | :--- | :--- |
| [`All-Hands-AI/OpenHands`](https://github.com/All-Hands-AI/OpenHands)（Software Agent SDK） | MIT | 不可变事件流（Event-Sourced State Machine）、动作/观察分离、容器沙盒解耦 | 重 Python 单体与全套自有 Web 壳，不符合我们 Go 硬底座 + 轻前端路线 |
| [`anomalyco/opencode`](https://github.com/anomalyco/opencode) | MIT | Client-Server 架构、LSP 诊断反馈闭环、75+ Provider 路由 | 偏向交互式个人编码助手，缺少隔离盲审、帕累托裁决与科研实验账本 |
| [`zorazrw/agent-workflow-memory`](https://github.com/zorazrw/agent-workflow-memory)（AWM） | Apache-2.0 | 从执行轨迹中抽离具体文件名/参数，归纳可复用的通用子流程模板 | 学术研究代码，需按我们的契约接入 SQLite FTS5/向量库并加防泄漏校验 |
| [`LeapLabTHU/ExpeL`](https://github.com/LeapLabTHU/ExpeL) | Apache-2.0 | 从成功/失败轨迹对比中提炼自然语言洞察与反模式池 | 需与 Google SIM 的“按共性 Harness 问题聚类”结合，并纳入端到端成本记账 |
| **Google DeepMind SIM（2026-11） & Dream-RSI（2026-09）** | 论文方法 | 外环自改进记忆（按共性 Harness 故障聚类、存预期 vs 实测、支持跨模型换代）+ 历史事件流离线重放剪枝 | 核心方法论，直接指导我们的外环记忆与事件流重放设计 |
| **SWE-Search / AFlow / Darwin Gödel Machine（DGM）** | 论文方法 | MCTS 树搜索 + 混合价值函数（硬测试+软 Critic）、工作流图搜索、经验档案驱动自我演进 | 与 Go 多 Worktree 调度器结合落地为轻量 $K$ 分支树搜索与三层进化阶梯 |
| **Temporal Durable Execution** | 架构模式 | 不可变事件流 + `AwaitingSignal` / `AwaitingJob` 挂起唤醒模式 | 早期无需部署重型 Temporal 集群，直接用 Go + SQLite WAL 实现轻量同构状态机 |

---

## 3. 受限或明确不拷贝的项目（Restricted）

| 项目 | 许可证 / 风险 | 处置结论 |
| :--- | :--- | :--- |
| [`charmbracelet/crush`](https://github.com/charmbracelet/crush) | **FSL-1.1-MIT**（Functional Source License，非宽松开源，两年后才转 MIT） | **仅作黑盒体验参考，严禁拷贝或衍生其源码** |
| **Unsloth 可选 Studio/UI 组件** | **AGPL-3.0** | 仅使用核心 Apache-2.0 训练库，不引入 AGPL 组件 |
| 历史 G0 审计中标记受限的上游（见 `docs/execution/g0/upstream/reuse-matrix.md`） | 如 `AI-Scientist` 受限许可、`karpathy/autoresearch` 缺许可文本 | 保持 `inspiration_only`，不拷贝源码进入产品树 |

---

## 4. 复用准入检查（新增任何外部依赖前必核）

1. 先核对许可证（优先 MIT / Apache-2.0 / BSD-3，拒绝对核心引擎有传染性的强 Copyleft 或受限条款）；
2. 明确它替代的是哪块“非创新轮子”，而不是稀释我们的 4 大核心创新模块；
3. 在 Go 侧优先零 CGO 方案，保持单二进制跨平台编译能力。
