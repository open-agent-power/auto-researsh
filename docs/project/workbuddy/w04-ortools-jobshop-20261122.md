# OR-Tools Job Shop 官方示例复跑

符合 [阶段计划](continuous-plan.md#阶段交付)的成熟工作流复用要求，完成 P1 的工程计算样板。固定到 OR-Tools commit `100f66e6242ab8bf8d32feb8f3bf086db66ae2b5` 的原始 `minimal_jobshop_sat.py`。GitHub blob 为 `a79406febd49176474364c5697f41eee1d91e849`，本机下载后按原字节复核。使用隔离的 `uv` 环境和 `ortools==9.14.6206` 运行原脚本。 [固定源码](https://github.com/google/or-tools/blob/100f66e6242ab8bf8d32feb8f3bf086db66ae2b5/ortools/sat/samples/minimal_jobshop_sat.py) · [官方样例与最优值](https://developers.google.com/optimization/scheduling/job_shop)

3 个作业、3 台机器、8 道工序的实际排程总工期为 **11**，与官方示例一致。实际机器顺序与网页示例不同。独立检查从冻结源文件读入工序约束，核对了全部工序、时长、作业内顺序、同机器无重叠及最大完成时间。穷举 72 种机器任务次序，44 种无环，最长路径算出的最优值也是 11。两次检查输出字节一致。

原脚本、官方参考值和校验结果在 `runs/ortools-jobshop-20261122`。

## 资源条件变化

冻结两种情境，固定工序、用时、先后关系和机器归属。在原条件下继续沿用工期 11 的原计划，新求解为零。在机器 1 从时刻 2 才可用的情境下，原排程中 `job_2` 首道工序在时刻 0 开始，触发一次 CP-SAT 重排。求解返回 `OPTIMAL`、新工期 **12**，独立穷举和逐工序可行性检查同样通过。两次分别实跑的结果字节一致。 [冻结条件及读取预算](../../../examples/research-designs/ortools-jobshop-availability.json)

这是同一官方例上的合成资源变更，用于验证配方能根据结果沿用或重排。

## 工作台接续

项目 `project-c1acdb9e8ac442568b3400040c2ebace` 保存 8 道工序、原排程、资源约束、沿用与重排的决定及已复核原回执。登记前重新比对上游文件身份、原运行和两个情境的可行性与最优值。第一次工作台读取因评价引用未匹配而等待，原记录保留。配方 v2 采用已有来源读取方法的评价引用，读取一次成功。

计划、来源登记、配方读取和报告分别用原请求重放。两个独立进程得到相同项目、快照与报告目录，项目仍只登记一次实际证据读取，报告各文件哈希复查通过。工作台接收的是已执行排程的原件与回执，CP-SAT 由固定脚本调用。 [配方](../../../examples/research-recipes/jobshop-evidence-review.json) · [工作台](http://127.0.0.1:18801/#/knowledge)

## 独立公开基准

从 OR-Library 固定 Fisher–Thompson FT06 和 Lawrence LA01，分别检查目录中的 36 和 50 道原始工序。机号和时长逐行与固定版本的 JSPLIB 对上。初始 CP-SAT 求解分别取得公开最优工期 55 和 666。一次准备因抄错归档哈希，在求解前被拒绝。纠正后封存并双跑，结果字节一致。 [OR-Library 原始实例](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/jobshopinfo.html) · [固定参考最优值](https://github.com/tamy0612/JSPLIB/blob/eea2b60dd7e2f5c907ff7302662c61812eb7efdf/instances.json)

两臂共享初始排程及每情境一次求解上限。条件未变时，按冲突触发的配方直接用原最优排程，固定流程重新求解。构造的停机情境把最重机器的最早可用时间推迟到使机器负载下界超过旧工期，两臂都要重排。FT06 新工期为 **56**，LA01 为 **667**，分别等于独立算出的机器负载下界。逐工序检查通过。总计四个情境结果一致，按需路线实际求解 **2 次**，固定路线 **4 次**。两份初始基线求解由双方共享，另行记录。

此结果覆盖固定作业、时长、目标以及只收紧机器最早可用时刻的情境。 [事前设计](../../../examples/research-designs/ortools-jobshop-orlib-availability.json)

## 控制器实际派发

注册 `scheduling.jobshop-availability`，以固定工序、已保存起点和本次设备可用时刻创建有界本地项目。配方经原 `ProjectController.advance_recipe` 派发。每个项目登记一笔检查动作。设备约束仍满足时，动作保留原排程，实际求解次数为零。有冲突时，动作保留受影响工序，调用一次隔离运行的 OR-Tools CP-SAT，并逐项验证新排程。

四个基准情境各有独立项目。FT06 的沿用与重排分别为 55 和 56，LA01 为 666 和 667，全部与前轮独立基准对上。四项原请求在两个进程重放结果一致，再从未装 OR-Tools 的本机环境重放四次，保存状态均一致。FT06 两个情境分别导出报告，清单中文件长度与哈希均通过。该轮证据在 `runs/ortools-jobshop-orlib-20261122/native`。 [执行配方](../../../examples/research-recipes/jobshop-availability.json)

## 从问题自动启动公开样例

在本机目录启用官方最小 Job Shop 示例后，从项目总览保留默认「按课题从知识库检索」，填写「在 OR-Tools 官方最小作业车间示例，若机器 1 从时刻 2 起可用，原排程能否沿用，以及最优总工期为多少？」并授权 1 次工具、1 次原件读取和 2 次行动。资料库自动匹配官方原件和两个已审核配方。先核对已保存排程是否与本题设备可用时刻冲突，再读取官方脚本第 28–32 行核对 8 道工序，最后交付同一运行的结论 JSON、PDF、Markdown、完整报告 JSON 和复现输入。

原排程的最优工期为 11。设备从时刻 2 可用时，原排程有 1 处冲突，一次 OR-Tools CP-SAT 求解认证新最优工期为 12。设备从时刻 0 可用时，沿用工期 11，新增求解 0 次。设备时刻由题目提供，示例工序来自 Apache-2.0 官方源文件。此入口只覆盖官方最小示例与一台设备的显式可用时刻。

从已有官方源码准备本机资料目录。可加 `--base-catalog` 把现有核准条目复制进新目录。用安装了 `ortools==9.14.6206` 和报告依赖的本机环境启动；新求解需要该固定求解器，回读已完成结果无需安装求解器。

```bash
python scripts/prepare_ortools_jobshop_catalog.py --original /path/to/minimal_jobshop_sat.py \
  --output /path/to/new-local-catalog --oks /path/to/oks
autoresearch-workbench --root /path/to/workbench --enable-local-actions \
  --research-catalog /path/to/new-local-catalog/catalog.json --oks-executable /path/to/oks
```

## 同项目接续新观测

`scheduling.jobshop-observed-availability` 使用新读到的结构化设备观测接续本项目最近的完成排程。将 `jobshop-machine-observation-v1` JSON 作为证据原件登记，选区 ID 为 `jobshop-machine-observation`，内容包含 `schedule_action_id`、`schedule_result_sha256` 和 `machine_available_at`。最后一项只填写本次明确观测的机器时刻，未列设备沿用当前约束。原登记、读取、控制器选择及求解各有回执。沿用路径核验保存排程可行性，约束放宽时重新求解最优值。

在项目 `project-6963b4fd2ee94ee583c70b6e66110fbf` 实际验证四轮，设备条件为构造观测。

| 轮次 | 结果 | 工期 | CP-SAT 调用 |
| --- | --- | ---: | ---: |
| 初始 FT06 | 沿用 | 55 | 0 |
| 机器 5 推迟到时刻 13 | 发现一处冲突后重排 | 56 | 1 |
| 再次确认时刻 13 | 沿用 | 56 | 0 |
| 从时刻 0 可用 | 约束放宽后重排 | 55 | 1 |

中途读取了一份错误引用初始排程的过时材料，控制器保存等待，额外求解和排程行动均为零。另一个进程重放 13 个原请求，项目快照和两次求解的账本均一致，报告各文件通过长度和哈希复核。原件和报告在 `runs/ortools-jobshop-orlib-20261122/continuation`。 [接续配方](../../../examples/research-recipes/jobshop-observation-continuation.json)

```powershell
$r = 'runs/ortools-jobshop-20261122'
uv run --no-project --isolated --python .venv/Scripts/python.exe --with 'ortools==9.14.6206' python -B "$r/minimal_jobshop_sat.py" | Set-Content -Encoding UTF8 "$r/recheck-solver.txt"
.venv/Scripts/python.exe -B scripts/check_ortools_jobshop.py --source "$r/minimal_jobshop_sat.py" --solver-output "$r/recheck-solver.txt" --upstream "$r/upstream.json"
uv run --no-project --isolated --python .venv/Scripts/python.exe --with 'ortools==9.14.6206' python -B scripts/run_ortools_jobshop_availability.py --design examples/research-designs/ortools-jobshop-availability.json --source "$r/minimal_jobshop_sat.py" --solver-output "$r/official-run.txt"
.venv/Scripts/python.exe -B scripts/register_ortools_jobshop_workbench.py --run $r --design examples/research-designs/ortools-jobshop-availability.json --root "$r/workbench"
uv run --no-project --isolated --python .venv/Scripts/python.exe --with 'ortools==9.14.6206' python -B scripts/run_ortools_jobshop_orlib.py --design examples/research-designs/ortools-jobshop-orlib-availability.json --archive runs/ortools-jobshop-orlib-20261122/jobshop1.txt
```

原生配方对照在产品根目录使用独立环境。将 `--root` 指向新目录执行，沿用同一目录和输入可以重放。

```powershell
$r = 'runs/ortools-jobshop-orlib-20261122'
$dependencies = @('--with','ortools==9.14.6206','--with','numpy==2.5.4','--with','scipy==1.18.1','--with','scikit-learn==1.9.1','--with','h5py==3.16.0','--with','reportlab==4.4.9','--with','matplotlib==3.11.2','--with','pypdf==6.10.0')
uv run --no-project --isolated --python .venv/Scripts/python.exe @dependencies python -B scripts/run_jobshop_project_cases.py --design examples/research-designs/ortools-jobshop-orlib-availability.json --archive "$r/jobshop1.txt" --results "$r/results-0.json" --root "$r/native"
uv run --no-project --isolated --python .venv/Scripts/python.exe @dependencies python -B scripts/run_jobshop_observation_cycle.py --initial "$r/native/sources/ft06-unchanged.input.json" --root "$r/continuation"
.venv/Scripts/python.exe -B scripts/run_jobshop_observation_cycle.py --root "$r/continuation"
```
