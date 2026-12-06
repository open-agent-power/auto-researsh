# 3 个共享 Docker 底座镜像（`docker/`）

按 [R1 工程指南](../docs/core/execution-and-division.md) 约定，整个 SWE 盲审与沙箱执行统一复用 **3 个非 root 离线安全共享底座**，禁止每题重复现装运行环境：

| 栈标识（`stack`） | 镜像标签（与 `domain.SharedSWEImages()` 一致） | Dockerfile | 运行约束 |
| :--- | :--- | :--- | :--- |
| `python` | `ar-base-python:3.12-slim` | [python.Dockerfile](python.Dockerfile) | `--network=none --read-only --cap-drop=ALL --user 65532:65532` |
| `go` | `ar-base-go:1.26-alpine` | [go.Dockerfile](go.Dockerfile) | 含 `gcc`/`musl-dev` 支持 `go test -race`，挂载 `/cache` 复用 `GOCACHE` |
| `node-playwright` | `ar-base-node-playwright:22-bookworm` | [node-playwright.Dockerfile](node-playwright.Dockerfile) | 支持 TS/JS 与无头 Playwright E2E，同样遵循 `--network=none` |

## 在具备 Docker 守护进程的宿主机构建与锁定 Digest

> 注意：当前本地研发容器未安装 `docker` 守护进程；实际启用 Tier-2 `rootless_docker` 裁判前，请在 Docker 宿主机按以下脚本构建并将 `@sha256:...` Digest 传入 `--docker-image-digest`。

```bash
docker build -t ar-base-python:3.12-slim -f docker/python.Dockerfile docker/
docker build -t ar-base-go:1.26-alpine -f docker/go.Dockerfile docker/
docker build -t ar-base-node-playwright:22-bookworm -f docker/node-playwright.Dockerfile docker/

# 查看不可变 RepoDigest，供 ar judge --isolation-mode rootless_docker --docker-image-digest 使用
docker inspect --format='{{index .RepoDigests 0}}' ar-base-python:3.12-slim
```

Go 侧注册表与别名映射见 [`internal/sandbox/images.go`](../internal/sandbox/images.go)。
