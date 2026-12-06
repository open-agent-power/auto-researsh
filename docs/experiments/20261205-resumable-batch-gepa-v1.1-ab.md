# EXP-004：`ar-solve batch` 断连续跑与 `R-SWE-02 v1.0 vs v1.1-gepa` 实跑配对对照（2026-12-05）
- **模式**：日常快跑（Mode 1 · 2 道跨语言真题 × 双配方 4 槽位两阶段中断续跑 + 独立 `ar judge` / `ar gate`；小样本探索，非 15+ 题正式晋升）
- **基线与对照**：`main` (`deebaca`) + `gemini-3.5-flash-lite` (`--stream`)；基线 `R-SWE-02 v1.0.0` (`40a5f8d0`) vs 候选 `v1.1.0-gepa` (`177173de`，启用 `stop_immediately_after_green_public_test`)
- **断连续跑实测**：Phase 1（`--max-slots 2`）完成 2 槽位耗资 `$0.003901`；Phase 2 重启续跑精准跳过已完成槽位（零重复扣费），仅跑剩余 2 槽位（总账 `$0.006441`，`frozen_unknown_usd=0`）
- **四维帕累托盲审对比**：盲审通过率 **`2/2 vs 2/2`**（100%）| 零回归 **`1.0 vs 1.0`** | 单题均费 **`$0.001951 -> $0.001270`（实降 `-34.9%`）**；`ar gate` 按 `<15` 题门禁诚实判 `inconclusive`
- **真实使用感与卡点**：`stop_immediately_after_green_public_test` 在公开测试 `exit_code=0` 且 `owned_paths` 门禁全过时直接进入终审，砍掉每题末尾多余的确认轮与重复跑测
- **结论与动作**：**保留** `ar-solve batch` 多仓续跑底座、Colab `--endpoints-file` 热加载与候选配方 `v1.1.0`；待 B 线 15+ 题垂类 1 题库就位后跑正式 Mode 2 晋升裁决
