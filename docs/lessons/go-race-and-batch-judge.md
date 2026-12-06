# Go `-race` 全测与 `ar judge` 批量判卷防超时经验

## 现象
- 运行 96 槽位全链路测试（`TestVertical1BatchJudgeGateMode2E2E`，含 48 路 Go `-race` 判卷）时，无并发争抢下耗时达 `467s`（近 8 分钟）。
- 在 `/teamwork` 终审阶段，3 个审查代理（Reviewer / Challenger / Auditor）同机并发运行各自的全量 `go test -count=1 -race ./...`，CPU 互抢直接触发 Go 默认 `10m0s`（`600s`）超时打回。

## 根因
1. **空缓存反复冷编译 `-race` 标准库**：`internal/judge` 隔离环境原先对每条 Go 试次都将 `GOCACHE` 指向空临时目录 `tempRoot/go-build`，导致 48 次 `go test -race ./...` 每次都从零编译 Go runtime 与 `-race` 标准库。
2. **多代理同机并发抢占**：多路 `-race` 全测并行会线性放大编译与调度耗时，突破 10 分钟默认上限。

## 最小有效修法与守则
1. **批量 Go `-race` 判卷复用只读构建缓存**：
   - 使用 `ar judge --batch-dir ... --concurrency 8 --go-cache "$(go env GOCACHE)"`（或在 Go 代码中传入 `judge.Options.GoCacheDir`），在保持 `HOME`/`TMPDIR`/`GOPATH` 与密钥环境变量严格剥离的前提下共享只读标准库编译缓存。
   - 实测收敛效果：无并发争抢下全量 `go test -count=1 -race ./...` 中 `internal/evalpack` 从接近 600s 超时边缘收敛至 `350.007s` 稳定通过。
2. **同机多代理禁止并行跑全量 `-race`**：
   - 多 Agent 终审时，只指定唯一收口方在无并发竞争下串行执行一次 `go test -count=1 -race ./...`，其余审查侧做窄范围验证或代码/边界检查。
