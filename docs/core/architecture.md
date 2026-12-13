# Auto Research 核心架构总纲（v2.0 封版 · 软件工程制片人模式与防腐闭环）

> **文档状态**：`Active Architecture v2.0`（2026-12-13 封版）。明确区分**双仓已落地并直接复用的真资产**、**正式冻结不再投入的历史模块**与**下一阶段最小试验田增量**。
>
> **唯一代码主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：`main`  
> **配套文档**：[核心原则与防腐机制（v2.0）](principles.md) · [分工、落地节奏与防膨胀规程（v2.0）](execution-and-division.md) · [开源复用与标杆清单（v2.0）](reuse-catalog.md)

---

## 1. 一句话定位：软件工程版的「制片人模式」闭环

- **放弃重型自建底座，聚焦真正壁垒**：底层写代码、跑终端、读改文件直接交给宿主 Agent（Antigravity / Codex / Claude Code + 现成 Skills）；`Auto Research` 本身专注做通用裸 Agent 管不好、但项目演进十轮后最致命的 **4 件事**：
  1. **开工前的体验与意图对齐**（反例选择题 + `Explicit Non-Goals` + 增量 `DeltaSpec`）；
  2. **垂类分库 + 外部实时权威源的双层知识资产治理**（Code-Anchored 死链检腐 + 人工显式淘汰）；
  3. **物理隔离防作弊的分层验证**（单向依赖防火墙 + 回归 `pass^k` + 仓外 Holdout 场景 + 视觉证据卡）；
  4. **低风险自动运维与双视角演进透明化**（普通用户只看功能体验与演进评测数据，技术抉择下沉给技术视角）。
- **跨领域扩展不变**：软件工程（SWE）是当前 1 号打穿主线；后续切入材料/生物/科学计算时，沿用同一 `DomainPack` 插件口与垂类知识分库（`kb-science`），底层隔离裁判与统计机制直接复用。

---

## 2. 软件工程项目闭环抽象：4 份活资产 × 6 阶段（含 L1 短路快车道）

### 2.1 四份同步演进的受控活资产
1. **`Project Profile`（项目宪法档案）**：技术栈、模块依赖图、关键架构决策、挂载的垂类知识库、以及 **`Explicit Non-Goals`（本项目明确不需要什么）**；
2. **`Living Delta Spec`（增量活规格）**：`v1 → v2 → v3` 增量需求契约链，每条增量绑定外部可验证的体验场景；
3. **`Code + Mechanical Enforcers`（源码 + 机械护栏）**：生产代码 + 静态边界防火墙 + 行为回归单测 + **仓外 Holdout 体验场景集**；
4. **`OKS Memory + Evolution Ledger`（资产知识库 + 演进流水）**：带 `code_anchors` 与适用边界的 5 类工程资产卡 + Append-only 项目演进记录。

### 2.2 六阶段闭环与自适应分流

```mermaid
flowchart LR
    S0["0. 痛点捕获\nIssue / 线上报错 / 体验吐槽 / 雷达"] -->|"介入A: 分诊筛查门\n去重去噪与L1-L3分级"| ROUTE{"风险分流"}
    ROUTE -->|"L1 低风险短路快车道\n修报错 / 补单测 / 清死代码"| S3["3. 沙盒实现\n独立Worktree · 宿主Agent执行"]
    ROUTE -->|"L2 / L3 新功能与高歧义"| S1["1. 体验与需求对齐\n加载Profile与垂类OKS\n反例选择题与Non-Goals"]
    S1 -->|"介入B: 体验边界签字"| S2["2. 垂直切片分发\n工单 + owned_paths + 验收指针"]
    S2 -->|"介入C: 契约冻结派发"| S3
    S3 -->|"介入D: L1物理门禁\n编译 / Lint / 边界防火墙\n不过直接打回自修"| S4["4. 分层评测验证\nL2回归pass^k + L3仓外Holdout\n生成PR原生视觉证据卡"]
    S4 -->|"介入E: 双视角终审\n低风险PR直出 / 体验交用户\nL3架构变更交技术人"| S5["5. 交付与反腐进化\n痛点固化回归集 + 流水记账\nCode-Anchored死链检腐"]
    S5 -.->|"演进流水更新 / 下一轮真实反馈"| S0
```

---

## 3. 现有双仓资产切分（真实基盘 vs 正式冻结，拒绝推倒重来）

本架构并非从零画大饼，而是直接嫁接团队已跑通的两座仓库真实资产：

| 资产来源 | 处置策略 | 具体模块与在 v2.0 中的角色 |
| :--- | :--- | :--- |
| **`auto-research-agentarts`（本仓 `main`）** | **核心主力保留** | - `ar check-boundaries` 单向依赖防火墙<br>- `internal/sandbox`（无网强化 Docker + 3 共享镜像）+ `internal/proxy` + `internal/judge` + `internal/gate`（5 条 SHA-256 核验 + `fallback_triggered` 剥离 + 4 类失败归因）<br>- `internal/domain`（`DomainPack` 插件口、SWE 1 号与 `scientific-computing` 2 号插件、`DeltaSpec`、`UserSimulator`）<br>- `internal/evalpack`（Vertical 1 16 题目录）+ `workers/python/{eval_stats,evolve_recipe}.py` |
| **`media-autoresearch`（已跑通的活样板）** | **范式与治理直接平移** | - `3+2` 深模块 Skills（`align-and-spec` 开工对齐 + `verify-and-evolve` 五层倒金字塔纠错）<br>- 标准内置 `oks/` 引擎（FTS5 分层预算召回、`1.8x` 反模式 Soul Boost、`profiles/`、`sync_oks.py --check`）<br>- `ASSET_SCHEMA.md` 资产卡生命周期（`raw → candidate → verified → deprecated`）<br>- 客观物理 Linter 思路（拒绝假布尔标记）+ 九宫格关键帧肉眼验片法 + `notify/latest.json` 轻推送 |
| **历史重型模块** | **正式冻结，不再投入** | - 自建 Go `internal/agentloop` / `internal/aci` 底层模型循环（执行交由宿主 Agent）<br>- 重型五页 Web 工作台与复杂 X6 画布编辑入口（保留作历史展示，不作新主入口）<br>- `src/autoresearch/` 早期跨学科原型 |

---

## 4. 5 类软件工程资产卡 & 双层防腐知识治理

### 4.1 层 A · 本地垂类知识库（按垂类物理分库，项目按需挂载）
按大垂类物理拆分（如 `kb-swe-core`、`kb-swe-web`、`kb-swe-backend`、`kb-media`、`kb-science`），每个项目在 `Project Profile` 中仅挂载所需的 1–2 个垂类库，只存**外部查不到的实战资产卡**：

| 资产卡目录 | 沉淀内容 | 防腐与淘汰规则 |
| :--- | :--- | :--- |
| **`project-profiles/`** | 项目宪法：目标、核心体验路径、技术栈、挂载垂类库、**`Explicit Non-Goals`** | 大迭代自动校对，命中 Non-Goals 一票否决 |
| **`arch-recipes/`** | 已验证端到端技术配方（脚手架、状态流、鉴权、任务队列组合） | 绑定回归用例；被新方案击败即显式 `supersedes` |
| **`component-cards/`** | 可复用公共模块与外部开源轮子 **Thin Adapter** 契约 | 绑定 `code_anchors`；依赖大版本变更或测试挂掉自动标 `stale` |
| **`eval-scenarios/`** | 真实痛点转化的回归断言、Playwright 用户流、仓外 Holdout 场景卡 | Production-to-Eval 只增不弱化；随功能下线同步归档 |
| **`anti-patterns/`** | 真实踩坑与 AI 常见作弊/偷懒模式（保留 `1.8x` 优先召回） | 底层问题已被 Linter/架构根治则 `deprecated` |

### 4.2 层 B · 外部实时权威知识源（分步挂载，绝不抄死文本入本地）
- **第 1 步（日常 SWE 95% 刚需，先只接这 3 个）**：**Context7 / 官方 Docs / GitHub Code Search**，实时核对框架新 API 与代码真值；
- **第 2 步（扩 `kb-science` 时再挂载）**：**arXiv / Semantic Scholar / OpenAlex** 实时论文检索；
- **防外部噪音硬规矩**：外部查回内容默认视为 **`raw` 灵感输入**，严禁跳过本地评测改主干；只有在本项目实跑验证有效，才沉淀薄资产卡，仅保留**「实证结论 + 适用边界 + 外部原文 ID 指针」**。

### 4.3 三道筛查与确定性除腐机制
1. **入库前筛查（Eval-Gated Promotion）**：`drafts/` 晋升 `wiki/` 必过冲突检测、五层倒金字塔去冗（能写成组件/Linter/单测的不写文字卡）、以及至少 1 次实测通过。
2. **召回时筛查（Scope + Non-Goals + Floor 拒答）**：先按项目技术栈与 `Explicit Non-Goals` 硬过滤，再过 `floor` 阈值与 Token 预算截断；无高匹配卡时宁可 **0 注入**。
3. **确定性除腐（放弃脆性多卡自动扣分）**：平时只记录干净的命中与通过流水；淘汰依靠两条铁证——**① Code-Anchored 死链检测**（每张卡声明 `code_anchors` 与 `last_verified_commit`，PR 修改对应路径或删 API 时 CI / `/compound-refresh` 自动标 `stale`）；**② 人工打回显式勾选**（介入 E 人工打回时可选勾选“是否被某张旧卡误导”）。

---

## 5. 四级递增验证体系 & 双视角人机界面

### 5.1 四级验证（覆盖正确性、稳定度、真实体验与防作弊）
- **L1 · 确定性物理门禁（毫秒~秒级全自动）**：编译、类型检查、Lint、`ar check-boundaries` 单向依赖防火墙、`owned_paths` 写锁检查、密钥扫描（不通过直接打回自修）；
- **L2 · 行为回归与稳定度**：外部行为回归集零退化 + 主路径 **`pass^k`** 稳定度核验；
- **L3 · 仓外 Holdout 真实体验验证**：CLI/后端跑仓外黑盒输入输出对照；Web/App 跑 Playwright 核心用户流并自动截出**改造前后关键帧拼图（九宫格）/ 录屏** + Rubric 满意度初筛；
- **L4 · 人类零负担终审（Proof-of-Work 证据卡）**：一页看清改了什么、L1/L2 通过状态、L3 实测截图或输出、以及一键回滚点，不逼人读 500 行代码 diff。

### 5.2 双视角人机界面（渐进挂载，绝不先建空壳平台）
- **普通用户 / 产品视角（默认主视角 · 零技术黑话）**：注意力只聚焦 **① 功能体验实际验证**（业务体验边界选择题 + 改造前后页面九宫格截图/录屏/实跑输出挑刺）与 **② 项目演进评测数据**（核心体验通过率、历史功能零退化率、前后耗时/返工对比与演进时间轴）。
- **技术人 / 架构师视角（后台折叠）**：承接 L3 高风险技术抉择、垂类知识库晋升/除腐、外部源配置、架构边界防火墙与根因堆栈。
- **零空壳分步载体**：
  - **起步期（< 15 轮真实演进）**：不单建重型 Web 面板，直接用 **GitHub PR Comment / CI Job Summary 自动生成的静态 Markdown/HTML 视觉证据卡**（内嵌 Playwright 九宫格拼图 + 指标表 + 反例核销表）承载；
  - **成熟期（攒够 ≥ 15 轮真实 `Evolution Ledger` 流水后）**：再自动编译生成极简静态只读 3 页面板（待拍板收件箱 / 纵向演进时间轴 / 4 指标防腐体检页）。
