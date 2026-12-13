---
id: antipattern-06-context-drift-and-unbounded-prompt-growth
title: 反模式 · 长程上下文漂移与 Prompt 无界膨胀
asset_type: anti-pattern
vertical: swe-core
status: verified
applies_to: [go, python, typescript, agents, llm]
when_not_to_use: 单轮零工具调用、总上下文恒小于 2K tokens 的极简问答接口
tags: [anti-pattern, context-drift, prompt-bloat, prefix-cache, compaction, agents]
code_anchors: [internal/agentloop/prefix_cache.go, internal/agentloop/loop.go, scripts/swe_vault.py]
last_verified_commit: 55eabf8
provenance: internal/agentloop PrefixCache 工程实践 + SWE Vault 预算门控规范
references: [https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents, https://platform.openai.com/docs/guides/prompt-caching, https://arxiv.org/abs/2307.03172]
verified_runs: 1
updated: 2026-12-13
---

# 反模式 · 长程上下文漂移与 Prompt 无界膨胀

## 典型失败模式（严禁出现）
1. **整份日志与历史全量滚雪球**：每轮把数万行编译输出、完整源码或全历史工具返回值原样追加进消息数组，引发 Lost-in-the-Middle 注意力坍塌、指令漂移与费用指数级飙升。
2. **动态头部击穿 Prefix Cache**：每轮在 System Prompt 开头插入当前时间戳、步数或乱序工具定义，导致 KV Prefix Cache 命中率归零、首字延迟（TTFT）暴涨。
3. **无门控灌入全量知识库**：不设相似度阈值与字符预算硬上限，把无关规范卡片整包注入上下文造成 Prompt Drag。

## 正反对照
```go
// BAD: 每轮变动 System 头部（毁掉 Prefix Cache）且原样塞入全量构建日志
sys := fmt.Sprintf("Time=%s Step=%d\n%s", time.Now(), step, baseRules)
msgs = append(msgs, ChatMessage{Role: "tool", Content: raw500KBBuildLog})

// GOOD: 静态前缀冻结 + 动态态后置 + 严格字符预算与首尾摘要截断
msgs := compiler.Compile(dynamicState, history) // StaticPrefixSHA256 跨轮恒定
msgs = append(msgs, ChatMessage{Role: "tool", Content: truncateHeadTail(rawLog, 4000)})
// 知识召回必过 floor 阈值与 --budget-chars 硬顶，未达标宁可 0 注入
```

## 机械验证与拦截
- 运行 `go test -count=1 ./internal/agentloop/...` 断言多轮执行中 `StaticPrefixSHA256` 恒定；`swe_vault.py recall` 强制校验 `--floor` 拒绝门控与 `--budget-chars` 总字数不超限。
