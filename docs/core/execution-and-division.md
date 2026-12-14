# Auto Research 分工、SWE 资产建设与落地节奏（v2.1）

> **文档状态**：`Active Plan v2.1`（2026-12-13 更新）。配合 [核心原则（v2.1）](principles.md)、[系统架构总览（v2.1）](architecture.md) 与 [开源复用与标杆清单（v2.1）](reuse-catalog.md) 使用。
>
> **唯一主仓**：`https://github.com/open-agent-power/auto-researsh.git` · 活跃分支：**`main`**

---

## 1. 当前第一优先级：尽快把「软件工程 5 组硬核手艺资产」建起来

在继续叠加复杂流程之前，必须先补齐最大的实质短板——**让系统真正懂软件工程**（对比 `media-autoresearch` 已沉淀 100+ 实操手艺卡，本仓当前 `kb/oks/wiki/` 仅有 5 张流程卡）：

1. **首批建设目标（15–20 张高密度实操手艺卡，零空泛理论）**：
   - **`ui-craft/`（4–5 张）**：视觉层次与排版留白、去 AI 紫青味（anti-slop）、五态完整性（加载/空态/正常/报错/局部失败）、高质感数据看板与表单体验；
   - **`backend-arch/`（4 张）**：分层边界与依赖倒置、SQLite WAL/事务与幂等账本、显式错误分类与超时重试熔断、并发 `-race` 与密钥隔离；
   - **`fullstack-recipes/`（3 张）**：REST/SSE 契约演进、异步长任务断点恢复、外部模型/工具薄适配与精简 Docker；
   - **`eval-and-qa/`（3 张）**：外部行为 TDD、Playwright 语义级主流程 E2E + Before/After 视觉对比、A/B 真实指标对照方法；
   - **`anti-patterns/`（4–5 张 · `1.8x` 优先召回）**：假数据演戏 UI、删改回归断言、过度抽象套壳、全局可变状态、硬编码路径/状态撕裂。
2. **每张卡的硬标准**：必须带**具体适用栈（`applies_to`）、明确不适用条件（`when_not_to_use`）、正反代码/样式样例、客观验收项与 `code_anchors`**；同步挂接 `sync_oks` 与死链检腐校验。

---

## 2. 落地全过程守住的 3 个防膨胀阀门

| 防膨胀阀门 | 防止什么坑 | 硬性执行做法 |
| :--- | :--- | :--- |
| **阀门 1 · 零责任转移 & L1 快车道** | 繁琐前置审批与中途反复弹窗烦死人、拖慢强模型 | 系统按 SWE 手艺卡默认把基本功做对；L1 小修直接短路进沙盒跑门禁；起飞后小错内部自愈消化，不中途折返 |
| **阀门 2 · 4 路自动数据 + 确定性除腐** | 靠人手记样本太少；纯脚本多卡自动扣分误杀好卡 | 机器自动收割 4 路信号（门禁账本 / 模拟体验 / `Human Fixup Diff` / 离线回放）；旧卡淘汰走「`code_anchors` 代码死链标 `stale` + 人工打回显式勾选」 |
| **阀门 3 · 渐进点亮，零空壳建设** | 没数据先画空面板、过早接用不上的外部源 | 外部实时源先接 **Context7 / 官方 Docs / GitHub**（`arXiv` 等扩 `kb-science` 再挂）；工作台在现有 `internal/api` + `r3-console.ts` 上增量接入 `dispatch/plan.json` 与 `evolution.jsonl`，并兼容 PR 视觉证据卡输出 |

---

## 3. 分步实施路线（考完期末后按「1 号真实试验田」推进）

1. **当下（期末周）**：主线代码停火优先复习；可按碎片时间快速铺设 **第 1 批 SWE 手艺资产卡**（把系统懂行的基本功先立住）。
2. **考后第 1 步 · 选定「1 号真实试验田」（一鱼两吃）**：直接绑定 **`media-autoresearch` 自身** 或 **接下来要交付的具体业务/比赛项目**，建好 `Project Profile`（含 `Non-Goals`）、挂载首批 SWE 手艺资产卡与 `code_anchors` 死链检测。
3. **考后第 2 步 · 打通「Go 硬控制面 + 工作台 4 视图 + 4 路自动记账」最小活回路**：
   - 在 `internal/api` + `frontend/src/r3-console.ts` 上接入 `dispatch`（分发拓扑与 4 门禁灯）、`evolution`（5 节因果时间轴与改造前后 UI/数据对比）与 `Human Fixup Diff` 自动捕获；
   - 接入 `ar check-boundaries` + 无网 Docker 回归 + Playwright 语义级截帧对比；
   - 先跑通 **L1 快车道自动运维** 与 **L2 端到端交付（只让人看 UI 审美、实际问题、真实评测对比与亲自体验）**。
4. **考后第 3 步 · 开启双速真实演进**：
   - 积累 15+ 轮真实演进与自动反馈流水后，上线快环在线策略权重更新（带衰减）与慢环 `evolve_recipe.py` 离线帕累托演进，用真实返工率与一次通过率验证收益后再复制到第 2 个项目。

---

## 4. 诚实可行性实底（用来定预期）

| 模块 | 当前工程可行性 | 关键边界 |
| :--- | :---: | :--- |
| **SWE 5 组手艺资产库 + L1/L2 硬门禁与边界防火墙** | **90%–95%** | 立刻见效，直接提升首次产出质量、消灭责任转移与架构腐烂 |
| **Web 工作台（分发/进度/因果演进）+ Playwright 截帧对比** | **85%+** | 直接复用现有 `internal/api` + `r3-console.ts` + `DESIGN.md`，零重造风险 |
| **4 路自动信号收割 + `code_anchors` 死链检腐 + 在线权重更新** | **75%–85%** | 严控策略臂数量（先从 2–3 个离散选项起步），防冷启动噪声 |
| **全自动运维与离线结构演进（GEPA / 工作流变异）** | **L1 80%+ / L3 全自动 <30%** | L1 低风险运维放手自动跑；L2/L3 坚守人工终审成品体验与数据对比 |

---

## 5. A / B / 云端三线协作归属（现有资产零浪费）

| 职责线 | 核心定位 | 负责资产与关键交付 |
| :--- | :--- | :--- |
| **主线 A（李昱鹏）**<br>*手艺资产 + 工作台体验 + 演进引擎* | 让产出的软件 UI 好看、体验顺手、系统随数据真实越变越强 | - 主导建设 `ui-craft/`、`fullstack-recipes/` 等 SWE 手艺资产卡与 Context7/Docs 实时源接入<br>- 升级 `frontend/src/r3-console.ts` 工作台（分发拓扑、进度灯、5 节因果时间轴、前后截帧对比）<br>- 迭代快环在线权重更新与 `workers/python/evolve_recipe.py` 离线演进 |
| **主线 B（陈向东）**<br>*硬控制面 + 隔离裁判 + 防腐治理* | 守住后端状态机与硬拦截、仓外 Holdout 真值、统计评测与资产防腐蚀 | - 维护升级 Go 硬控制面（`internal/store` Checkpoint、`internal/stopgates` 硬拦截、`internal/api` 扩展路由）<br>- 主力复用 `ar check-boundaries`、`internal/sandbox` / `judge` / `gate` / `domain` / `evalpack` 与 `eval_stats.py`<br>- 负责 `backend-arch/`、`eval-and-qa/`、`anti-patterns/` 资产卡、`code_anchors` 死链检测与 Mode-2 晋升 |
| **云端定时任务（Gemini）**<br>*前沿雷达 + 低成本蒸馏* | 持续补给前沿软件工程实战案例与反模式素材 | - 定期蒸馏优质工程实践入 Drive `AutoResearch-OKS/04-References-and-Muse/`，经筛选沉淀进 5 组 SWE 资产草稿池 |
