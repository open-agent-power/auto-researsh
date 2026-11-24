# ARM64 运行镜像依赖的元数据核对

对 `79f25b9` 的 `agentarts/requirements-runtime.lock` 用 Linux aarch64、CPython 3.12.16 的环境标记核对。60 项锁定声明中，59 项适用于该目标，`pywin32==312` 由 Windows 条件排除。59 项都有未撤回、标签匹配的发行 wheel，其中 48 项可用通用 wheel、11 项选择 ARM64 原生 wheel。核过每份候选 wheel 的 Core Metadata，88 条生效依赖关系全部有相容的固定版本。锁文件 SHA-256 为 `a2af21258a24115e29997d80dfd7ae0b8e65e84f2be9e14ef7cc38b4ab82a485`。 [锁文件](../../../agentarts/requirements-runtime.lock)

| 选中原生包 | 适用的 ABI 标签 | 已声明的最低 glibc |
| --- | --- | ---: |
| cffi 2.1.1、httptools 0.9.0、pydantic-core 2.50.1、pymongo 4.18.2、PyYAML 6.0.3、uvloop 0.23.0 | `cp312-cp312` | 2.17 |
| cryptography 50.0.2 | `cp311-abi3` | 2.17 |
| watchfiles 1.3.0 | `cp310-abi3` | 2.17 |
| NumPy 2.5.4、SciPy 1.18.1、scikit-learn 1.9.1 | `cp312-cp312` | 2.27 |

沿本机离线构建所用的 `setuptools==84.2.1`、`wheel==0.48.0` 和 `packaging==26.3` 也核到了通用 wheel。三项构建准备依赖与运行依赖分开记录。

## 基础镜像和当前构建器

现有 Python slim 镜像索引 `sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b` 包含 `linux/arm64/v8` 子镜像 `sha256:c61cffc3bacb94ed026ff8b45d5114b7693dd0420baca0a1ace0e3d0ce9035fd`。它的配置同时声明 `architecture=arm64` 和 `PYTHON_VERSION=3.12.16`。此次仅查询 OCI 索引和配置。 [Docker 官方 Python 镜像](https://hub.docker.com/_/python)

本机 Docker 29.9.2 的默认 BuildKit v0.34.0 只报告 `linux/amd64` 及其 v2–v4 变体。主机未看到 aarch64 模拟注册或 `qemu-aarch64-static` 可执行件。现有 Dockerfile 中的 pip 安装和用户初始化需要能执行 ARM64 用户态的构建器。当前本机缺少这个构建条件。先前 amd64 证书链错误和离线安装验证分别保留。ARM64 镜像构建、运行、SWR 发布和平台验证仍待完成。 [本机 amd64 构建和恢复记录](p4-local-runtime-image-20261123.md) · [镜像定义](../../../agentarts/runtime.Dockerfile)

## 可核对的元数据

通过 PyPI 的版本 JSON 保存候选文件、原始 SHA-256、`Requires-Python` 和撤回状态，再读取候选文件的 `.whl.metadata` 检查 `Requires-Dist`。按目标架构、Python 版本和 ABI 筛选文件名，并按同一目标环境执行依赖标记。接收上限为每份元数据 512 KiB。实收 124 份包元数据共 2,735,322 字节，未下载 wheel 内容。单次包查询可用下列接口复核。 [PyPI JSON API](https://docs.pypi.org/api/json/)

```bash
curl -fsSL --max-time 10 --max-filesize 524288 \
  https://pypi.org/pypi/scipy/1.18.1/json
docker buildx imagetools inspect --raw \
  docker.io/library/python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
```

完整候选文件名、发行哈希、元数据哈希和筛选结果保存在 `/workspace/scratch/p4-arm64-dependency-audit/verification/pypi-arm64.json`，SHA-256 为 `7913dfb4e42fdd66e94f607f304ca197fac390ddd3aceb3b394ae56a6f002be1`。同目录保存基础镜像索引、ARM64 配置和本机架构观察。没有拉取新镜像或运行 ARM64 容器。

## 11 月 24 日本机模拟实跑

在同一 x86_64 云电脑上，用 Debian 已核验的 QEMU 7.2.22 运行来自官网 OCI 子镜像的 AArch64 CPython 3.12.16。匹配四层的下载摘要和解压摘要，原生 `_sqlite3`、`_hashlib`、NumPy 2.5.4、SciPy 1.18.1 和 scikit-learn 1.9.1 的 AArch64 扩展均实际加载。验证了 SQLite 查询、SHA-256、BLAS 点积和哈希调用。59 个已审 pin 按发行哈希实际安装，再装入应用 `d932304` 的相同 wheel。所有验证项目都在独立临时目录，识别依赖和回路未消耗拟合或付费模型。

原锁支撑 SDK 进程开始监听。另走 UCI 安装路径时，旧包因传递导入缺 `h5py` 停止，原错误留存。官方已有 pin `h5py==3.16.0` 的 AArch64 wheel 为 5,198,852 字节，SHA-256 为 `ff24039e2573297787c3063df64b60aab0591980ac898329a08b0320e0cf2527`。离线补上该 pin 后，真实 ARM 版解析器通过中英文样本线性提问、变量校验及因果和非线性负例。修正同步到运行锁。

锁修正后，以同一实际安装运行两次 AgentArts SDK 0.1.8 进程。两个 `/ping` 均正常，按相同请求创建或重放同一个本地 Matbench campaign，并读回同样的状态。两个进程的传输 ID 不同，应用记录和 SQLite SHA `3cc92685473cc47dea7897b2eab2b2456ef01df865421b3bc0e9551936e0d75e` 完全一致。仅使用本机回环，共零次拟合、零次云平台调用。真实原生 ARM64 构建器、完整 Docker 构建、SWR 推送、AgentArts 在线调用与 Trace 仍待验。 [现行锁](../../../agentarts/requirements-runtime.lock)

本机执行、原失败、原生扩展及双进程回执归档于云电脑 `/workspace/scratch/auto-research-live-20261124/evidence/arm64-emulated-d932304.tar.xz`，SHA-256 为 `0975343295a141642f30d17054668e5cba09cc865fd3beb3f6c0c8188939c1e6`。


## 11 月 24 日 ARM64 OCI 成形与隔离重放

在 x86_64 主机上用核过的四层官方 Python `linux/arm64/v8` gzip，装配 `5036013` 的发行 wheel、运行上下文和依赖层。四份公开层共 43,542,916 字节，按既定摘要重新获取，未购买资源。层压缩摘要、解压 diff ID、60 条生效依赖和 239 个 AArch64 `.so` 都实际核验。应用按 OCI 中的 UID/GID 10001、`/app`、`python -m autoresearch.runtime` 和 8080 启动。OCI manifest 为 `sha256:bc74ff26fb18fe29fa1bd51637d9ed143ccadc9e5bac0ac48131926c9d638370`，布局保留在云电脑 `/dev/shm/sol-arm-check/oci503/image/`。

在隔离的 Bubblewrap 临时文件系统按序解包该布局，复核所有层的字节。使用显式 QEMU 和临时测试帮助程序，实际执行镜像自带的 Python、命令和环境。镜像层中的原所有者元数据单独校验，无特权解包沿试验环境 UID。两个独立 SDK 冷进程均返回健康，按原请求创建及查询同一 Matbench campaign，SQLite SHA-256 均为 `88a07d1b8497566643bca7d0aa80df0c11e293f644e88faffe594b4514b9076d`，实际耗用零试验，平台 Trace 未验。原解包命令处理合成 `/proc` 目录时的失败保留。退出后释放临时文件系统。主要执行和构建核验归档 SHA-256 为 `d852453af82b31ac74694529c753123e795c75144abce3950b40810801cdd179`。

以真实新旧发行 wheel 和上下文逐路径对照。`4989d89` 无新增依赖，复用原五层并增加 70,081 字节的压缩应用层。此前 521 个应用路径与原层一致，更新 11 个路径。新 manifest 为 `sha256:af13bd6e6aa6fd23eed085f6113dfd602396813084ce0be0127220fb159d26e1`，布局在 `/dev/shm/sol-arm-check/oci4989/image/`。六层经隔离解包，执行前核对 11 个更新路径，以 UID 10001 实际启动 SDK 0.1.8，回读健康及同轮 Matbench campaign 状态，耗用零试验。SQLite SHA-256 为 `4694265714b58b092c33b51067c6a912bac781a4b392257b79c9caf72426bc8b`。执行回执、描述符及增量层保存在云电脑 `/workspace/scratch/auto-research-live-20261124/evidence/oci4989-descriptors-and-runtime.tar.xz`，SHA-256 为 `d55cb7779ead679bef4fe6440933d3a9d241562853dad273ccc235f820ac04ee`。原生 ARM64 硬件、完整 Dockerfile 构建、SWR 和 AgentArts 线上验收仍待完成。
