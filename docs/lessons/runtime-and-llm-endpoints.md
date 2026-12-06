# 运行时环境与外部通道避坑清单

## 1. 临时 Colab / vLLM 隧道（`*.lhr.life`）
- **开跑前先带鉴权探活**：免费 SSH 隧道闲置或断连重起后会分配新子域名，旧域名直接返回 `HTTP 502: no tunnel`；测试 `/v1/models` 需带 `Authorization: Bearer <KEY>`，否则可能报 `401`。
- **Qwen2.5-Coder 工具调用兼容**：若 vLLM 未加 `--enable-auto-tool-choice --tool-call-parser hermes`，模型会把工具调用放进 `choices[0].message.content` 的 JSON 中（而非 `tool_calls`）。服务端建议加 `hermes` parser，客户端侧 `internal/agentloop/helpers.go` 的 `extractToolCalls` 已内置 XML/fenced/raw JSON 兜底解析。
- **动态热加载 + 严禁入库**：多仓批跑配合 `--endpoints-file` 热加载切换新隧道地址；任何私有隧道域名、API Key 与 OAuth 凭据**绝不写入代码、日志文档或 Git 提交**。

## 2. Google Drive 云端知识库同步（`AutoResearch-OKS/`）
- **本机 IPv6 超时分流**：本机 Linux 访问 `oauth2.googleapis.com:443` 易出现 IPv6 `i/o timeout` 卡死；涉及 `AutoResearch-OKS/` 上传或大规模云端资料库读取时，**直接交给云端会话执行**，不在本机死等。

## 3. Node.js 24+ `node --test` 行为差异
- **勿传目录参数**：在 Node 24 下执行 `node --test tests/` 会报 `Cannot find module .../tests` 失败；统一改用无路径 `node --test` 或传入显式测试文件路径（例如 `node --test _ar_hidden_eval/semver_hidden.test.mjs`）。
