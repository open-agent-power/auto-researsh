# Auto Research 核心架构总纲（v2.1 · 硬控制面、工作台、SWE 手艺资产与自动演进）

> **文档状态**：`Active Architecture v2.1`（2026-12-13 更新）。明确**保留 Web 控台 + Go 硬控制面 + Python 演进引擎**，彻底告别纯 Skills 软约束与责任转移，聚焦**补齐 SWE 实战手艺资产库**与**4 路全自动演进闭环**。
>
> **唯一代码主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：`main`  
> **配套文档**：[核心原则与防腐机制（v2.1）](principles.md) · [分工、资产建设与落地节奏（v2.1）](execution-and-division.md) · [开源复用与标杆清单（v2.1）](reuse-catalog.md)

---

## 1. 总体架构：Go 硬控制面 + Web 实时控台 + Python 真实演进 + 可插拔执行器

```mermaid
flowchart TB
    UI["Web 实时工作台 (frontend/)\n任务分发拓扑 · 实时进度与4门禁灯 · 前后对比与演进因果链 · 双视角切换"]
    UI <-->|"HTTP + SSE 实时流 (internal/api)"| CP

    subgraph CP["Go 确定性硬控制面 (不靠纯Skills祈祷模型听话)"]
        direction LR
        FSM["持久化状态机 FSM\n(SQLite WAL Checkpoint\n断电恢复 / 回滚)"]
        MID["硬拦截中间件\n按阶段物理开关工具权限\n硬拦越界写/删测试/Non-Goals"]
        CTX["上下文精准装配\n按修改路径反查code_anchors\n自动挂载SWE手艺卡与反模式"]
    end

    CP <-->|"薄适配调度"| WORKER["宿主强模型执行器\nCodex / Claude Code / Antigravity / 本地vLLM"]
    CP -->|"断网Docker盲审 + 回归 + Playwright模拟体验"| EVAL["隔离验证与裁判网关\n(sandbox / judge / gate)"]

    KB["双层防腐知识库\n本地垂类SWE手艺资产卡 (vault/ ↔ oks/)\n+ 外部实时权威源 (Context7 / Docs / GitHub)"] <-->|"按项目挂载 / 锚点死链标stale"| CP

    EVAL -->|"4路全自动反馈信号"| EVO["Python 演进引擎\n快环: 策略与卡片权重在线更新(带衰减)\n慢环: evolve_recipe.py 离线帕累托进化"]
    EVO -->|"冻结胜出配方 / 更新回归防线"| CP
```

---

## 2. 端到端核心机制：消除中途打断与折返的三段式闭环

把所有复杂过程抽象为 **4 个核心对象**（`预演/任务单`、`自动驾驶流水线`、`成品证据包`、`自动演进账本`），分三段运转：

1. **阶段 1 · 自动推演与极简起飞（无必要绝不烦人）**：
   - **L1 低风险维护**（明确报错、小 Bug、补单测、清死代码）：**直接短路进后台执行**，零人工前置打扰；
   - **L2 / L3 新功能与核心体验变更**：后端先自动扫描受影响模块、检索对应 SWE 手艺卡与 `Explicit Non-Goals`；工程师该扛的技术细节（边界校验、空态/加载/报错态、兼容性、测试写法）**由系统按 SWE 手艺资产直接按高标准默认做对**，仅在存在真正产品方向分叉时一次性极简确认，随即锁死起飞。
2. **阶段 2 · 后台自动驾驶与内部自愈（零中途折返）**：
   - 后端状态机按阶段物理管控权限与门禁：写代码 → L1 物理/边界检查 → L2 回归测试 → L3 仓外 Holdout 与 Playwright 模拟用户体验验证；
   - 任何测试失败、边界违规或截图异常，**全部在沙盒内部自动把报错回灌给执行器重修（受硬上限约束）**，绝不中途反复弹窗折返找人；仅触及重试/预算熔断上限或前置条件彻底矛盾时才带完整死因停机。
3. **阶段 3 · 成品体验交付 + 4 路信号全自动演进**：
   - 交付给人的不是几百行代码 diff，而是直接聚焦你最关心的 **4 件事**：**UI 改前/改后实拍对比（前端变动才触发 Playwright 视觉对比，纯后端改动仅跑确定性单测/契约/压测门禁）、解决的实际问题、真实数据评测对比（通过率/零退化/耗时/成本）、以及可点击的真实体验**；
   - **彻底解决“靠人手工记录样本不够”**——后端自动静默收割 **4 路信号** 驱动演进：
     1. **机器硬账本**：一次通过率、内部自愈重试次数、门禁拦截分布、耗时与费用；
     2. **自动化模拟体验**：`UserSimulator` + Playwright 自动走完整用户流、测试异常输入与视觉体检，先替人筛掉 90% 明显坏版本；
     3. **真实仓库与运行事件流**：GitHub Issue、CI 失败、运行报错日志，以及 **PR 合并前人类亲手微调的 `Human Fixup Diff`**（零填表摩擦，自动沉淀为新回归用例与反模式）；
     4. **离线基准批量对照**：冷启动期用历史真实 Bug / 改造用例离线回放对比，不靠人工攒量即可淘汰差流程。
   - **双速真实演进**：日常运行按真实成败、返工惩罚与成本（带时间衰减）更新策略/配方路由权重；攒够批次轨迹与纠偏样本后，由 `evolve_recipe.py` 离线做帕累托演化与工作流优化，经仓外 Holdout 复验胜出才冻结升版。

---

## 3. 核心补短板：软件工程 5 组实战手艺资产库（`vault/` ↔ `oks/`）

> **为什么这是当前最高优先级**：`media-autoresearch` 之所以能做到“人只看审美、看数据、真实体验”，是因为其 `vault/` 沉淀了 100+ 张实操剪辑、视觉、剧本与避坑手艺卡；而本仓目前 `kb/oks/wiki/` 仅有 5 张流程卡。**尽快建厚 SWE 硬核手艺资产，才能彻底消除“系统不懂行→把责任转给人”的病根。**

### 3.1 本地垂类资产库（按垂类物理隔离：`kb-swe-core` / `kb-swe-web` / `kb-swe-backend` / `kb-science`）
沿用 `media-autoresearch` 验证成熟的生命周期（`raw → candidate → verified → deprecated`）、FTS5 分层预算召回、`1.8x` 反模式优先加权与 `sync_oks --check` 零漂移校验，快速建设 **5 组可召回 SWE 手艺卡**（每张卡须含具体正反代码/样式样例、验收标准、`applies_to`、`when_not_to_use` 与 `code_anchors`）：

| 资产组 | 解决什么核心能力（替代人工反复教） | 首批建设内容 |
| :--- | :--- | :--- |
| **`ui-craft/`** | 让产出的页面直接过「UI 审美与体验」关 | 视觉层次/排版/留白/色彩语义铁律、去 AI 紫青塑料味（anti-slop）、完整五态（加载/空态/正常/报错/局部失败）、表单保草稿与响应式、高质感克制数据看板 |
| **`backend-arch/`** | 让后端默认具备资深工程师可靠性 | 模块分层与依赖解耦、数据建模/SQLite WAL/事务与幂等、超时重试熔断与显式错误边界、并发 `-race` 防护、配置与密钥隔离 |
| **`fullstack-recipes/`** | 端到端做出能跑、好改、不崩的完整应用 | REST / SSE 契约演进、异步长任务断点恢复、外部模型/工具薄适配（Thin Adapter）、精简 Docker 构建与环境规范 |
| **`eval-and-qa/`** | 自动产出可信的「真实数据评测对比」 | 外部行为 TDD（拒绝脆 Mock）、API 契约与并发测试、Playwright 语义级 E2E 与视觉截帧对比、配对 A/B 指标对照方法 |
| **`anti-patterns/`** | `1.8x` 优先召回，源头掐死 AI 高频蠢错 | 假数据演戏 UI（Fake AI Theater）、为过测试删改断言、过度抽象套壳、全局可变状态、硬编码路径/端口、N+1 查询、报错白屏与状态撕裂 |

*(另配项目级 **`project-profiles/`** 记录单项目目标、技术栈、挂载的垂类库与 `Explicit Non-Goals`。)*

### 3.2 外部实时权威知识源（分步挂载，绝不抄死文本）
- **第 1 步（日常 SWE 95% 刚需）**：接入 **Context7 / 官方 Docs / GitHub Code Search** 实时核对框架新 API；
- **第 2 步（扩 `kb-science` 时再挂）**：接入 **arXiv / Semantic Scholar / OpenAlex**；
- 外部查回内容默认视为 `raw` 输入，必须经本项目实测有效才沉淀薄卡片（只存实证结论 + 适用边界 + 外部 ID 指针）。

---

## 4. Web 实时工作台改造蓝图（基于现有 `internal/api` + `frontend/src/r3-console.ts`）

严格遵循 [DESIGN.md](../../DESIGN.md)（雾色画布、毛玻璃 HUD、实色内容卡、鼠尾草/砂色/薰衣草/玫瑰语义标签、零伪造诚实守则），**保留并原地升级现有 Go HTTP/SSE 后端与 TS 前端**，顶部提供 **`产品体验视角（默认）` / `技术架构视角`** 切换：

| 页面（原地升级现有 4 页） | 解决用户的核心诉求 | 产品体验视角（默认）看到什么 | 技术架构视角（后台）展开什么 |
| :--- | :--- | :--- | :--- |
| **1. 总览与拍板收件箱 (`overview`)** | 全局掌控、零负担拍板 | 在跑任务概览、核心体验通过率与零退化状态、待终审成品证据卡 | L1/L2/L3 分流统计、熔断告警、预算/耗时账本 |
| **2. 任务分发与实施进度 (`research`)** | **看清任务分发 + 实施进度** | 痛点如何分流（L1 快车道 / L2 垂直切片）只读拓扑 + 各工单 6 阶段进度条与 4 盏门禁灯 + 实时里程碑/最新截图 | `owned_paths` 写锁、Worktree 分支、Checkpoint 回滚入口、SSE 原始工具与测试流 |
| **3. 演进逻辑与实测对比 (`experiments`)** | **看清演进逻辑 + 真实评测对比** | **5 节纵向因果时间轴**：① 触发痛点 → ② 改动范围与 Non-Goals → ③ 执行路径 → ④ 改造前后 UI 截帧/指标真实对比 → ⑤ 新增永久防线；附真实趋势图 | 4D 帕累托详情、策略路由权重演化、`Human Fixup Diff` 归因记录 |
| **4. 垂类资产与防腐体检 (`knowledge`)** | **资产库治理与防腐蚀** | 5 组 SWE 手艺资产浏览、已验证方法清单 | `code_anchors` 死链 `stale` 预警、人工打回待汰卡、Mode-2 晋升与 `/compound-refresh` 操作 |

### 后端极轻数据扩展（复用现有 `internal/api/server.go`）
仅在 `runs/` 下新增两份追加式事实源（零额外重型数据库）：`runs/dispatch/<id>/plan.json`（分发契约与依赖图）与 `runs/evolution.jsonl`（5 节因果演进账本）；`internal/api` 增量暴露 `GET /api/v1/dispatch`、`GET /api/v1/evolution`、静态截图路由与 `POST /api/v1/runs/{id}/decision`（终审通过/微调/回滚）。同时该数据可直接渲染为 GitHub PR 视觉证据卡，一份事实源双端复用。

---

## 5. 现有双仓真实资产切分（零浪费、不重造）

- **直接保留并升级（本仓 `main`）**：`internal/store`（SQLite WAL 账本与 Checkpoint 底座）、`internal/stopgates` / `sandbox` / `proxy` / `judge` / `gate` / `domain` / `evalpack`、`ar check-boundaries`、`internal/api`、`frontend/src/r3-console.ts`、`workers/python/{eval_stats,evolve_recipe}.py`。
- **直接平移治理范式（`media-autoresearch`）**：`vault/ ↔ oks/` 双向零漂移架构、资产卡生命周期与 `1.8x` 反模式加权、客观物理 Linter 哲学、五层倒金字塔纠错（视频拉片专用规则已剔除，UI 验收改用 Playwright 改前/改后对比与 DOM 溢出断言）。
- **正式冻结不再投入**：自研底层模型循环（`agentloop` / `aci` 转为外包调用现成强宿主执行器）、旧五页复杂跨学科研究工作台与 `src/autoresearch/`。
