# 运行时环境与外部通道避坑清单

## 1. 临时 Colab / vLLM 隧道（`*.lhr.life`）
- **开跑前先带鉴权探活**：免费 SSH 隧道闲置或断连重起后会分配新子域名，旧域名直接返回 `HTTP 502: no tunnel`；测试 `/v1/models` 需带 `Authorization: Bearer <KEY>`，否则可能报 `401`。
- **Qwen2.5-Coder 工具调用兼容**：若 vLLM 未加 `--enable-auto-tool-choice --tool-call-parser hermes`，模型会把工具调用放进 `choices[0].message.content` 的 JSON 中（而非 `tool_calls`）。服务端建议加 `hermes` parser，客户端侧 `internal/agentloop/helpers.go` 的 `extractToolCalls` 已内置 XML/fenced/raw JSON 兜底解析。
- **动态热加载 + 严禁入库**：多仓批跑配合 `--endpoints-file` 热加载切换新隧道地址；任何私有隧道域名、API Key 与 OAuth 凭据**绝不写入代码、日志文档或 Git 提交**。

## 2. Google Drive 云端知识库同步（`AutoResearch-OKS/`）
- **本机 IPv6 超时分流**：本机 Linux 访问 `oauth2.googleapis.com:443` 易出现 IPv6 `i/o timeout` 卡死；涉及 `AutoResearch-OKS/` 上传或大规模云端资料库读取时，**直接交给云端会话执行**，不在本机死等。

## 3. Node.js 24+ `node --test` 行为差异
- **勿传目录参数**：在 Node 24 下执行 `node --test tests/` 会报 `Cannot find module .../tests` 失败；统一改用无路径 `node --test` 或传入显式测试文件路径（例如 `node --test _ar_hidden_eval/semver_hidden.test.mjs`）。

## 4. WSL2 Rootless Docker 构建代理与 `65532` subuid 缓存挂载
- **构建镜像显式传宿主网络与代理**：Rootless Docker 默认 `slirp4netns` 不会继承 WSL2 宿主的 `127.0.0.1:7890` 环境变量，直接 `docker build` 会卡在 `apt-get`/`apk` 超时；统一加 `--network=host --build-arg HTTP_PROXY=http://127.0.0.1:7890 --build-arg HTTPS_PROXY=http://127.0.0.1:7890`。
- **非 root 容器（`--user 65532:65532`）缓存写权限**：Rootless 命名空间将宿主用户映射为容器内 `uid=0`，而容器内 `65532` 映射为宿主从属 `subuid`（如 `165531`）。若宿主以 `0755` 创建并 bind-mount `-v host_cache:/cache:rw`，Go 编译缓存（`mkdir /cache/go-build`）会报 `permission denied`；需使用 `--tmpfs /cache:rw,exec,nosuid` 或将共享缓存目录设为 `01777`，清理 `65532` 落盘的 `0700` 子目录时通过 `docker run --rm --user 0:0` 回收。
- **已装 Docker 的 Linux 宿主跑 `internal/judge` 禁降级单测**：`judge_test.go` 中 `TestJudgeRejectsTamperedArtifactsAndNoSilentDowngrade` 断言无 Docker CLI 时返回 `ErrSilentDowngradeForbidden`；在已装 `/usr/bin/docker` 的 Linux 机器上需收窄 `PATH`（或由 B 线补 `t.Setenv("PATH", t.TempDir())`）避免真实调用 `docker run sha256:deadbeef` 转为 `infra_error`。
