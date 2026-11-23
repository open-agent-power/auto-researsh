# ed4c2df 最终运行包与宿主恢复核对

固定提交 `ed4c2df459e41ecebcdce9c1e53ca60dc82194d9` 经现有打包器在两个进程分别构建。ZIP 逐字节相同，共 1,610,563 字节、227 项。226 个源文件逐项核对 Git 与清单。其中唯一数据资源仍为附 CC BY 4.0 署名的 Matbench 钢材快照。 [受限范围打包器](../../../scripts/build_runtime_bundle.py)

| 证据 | SHA-256 |
| --- | --- |
| 最终候选 ZIP | `6db8a55e74952533c2e80f79fd6256ef6fe8c73baf68d378abe2a08d355bdac0` |
| 包内来源清单 | `95d1bb390317f1aea11e9f12b4346dff5839e8704946d8142828717aec9c66c9` |
| 包内 `app.js` | `170fbab1545fd561a1f1d7e2813f53784b703d40a3128ade49a53bdd43cac07d` |

## 构建额度和实际恢复

Dockerfile、项目包元数据和运行锁与已验证的 `a8ef6eb` 镜像输入一致。离线 pip 依赖缓存仍在，记录大小约 383.1 MB。新 `src` 变更会重新执行源码复制和项目安装。当前 Docker 使用 VFS，重建这两步涉及复制继承的层，保守的占用估计高于本轮新增 150 MiB 的上限。最终候选镜像因此待构建。旧镜像和专用数据卷仍在。 [旧镜像的离线构建和私有容器证据](p4-local-runtime-image-20261123.md)

取最终 ZIP 的原样源码，用宿主已有的 AgentArts SDK 0.1.8 启动两个独立回环服务进程。两次实际调用 `/ping`，用同一个应用请求创建或恢复一份 Matbench campaign，再读取状态。原项目 `3ad17d46879e4d68a2fc3c4d1f2666af` 的响应与 SQLite 文件哈希 `361e91bb4d7728501f20d21d011501a1e01c337e333af1de9a6ded4b14e9baf3` 在冷启动前后完全相同。网络跟踪只见本机回环，没有外部连接，运行拟合与用量为零。

宿主验证使用 Python 3.12.14、NumPy 2.2.6、SciPy 1.18.1 和 scikit-learn 1.8.0。候选容器按原锁拟用 NumPy 2.5.4 与 scikit-learn 1.9.1，仍需独立构建和实跑。 [SDK 检查脚本](../../../scripts/verify_p4_local_sdk.py)

本轮 ZIP 和回执保存在 `/workspace/scratch/p4-final-runtime-ed4c2df/`。`verification/bundle-verification.json` 的 SHA-256 为 `188ceef03d0323ad45d58eee5860aa0c2dea4abe735e9d510292b358bbfb4757`，`verification/candidate-host-sdk.json` 为 `c111f89f80c2008667b5871c8c3e9553cad3f689da84469dd0d6cf157bc7f14b`。

`8a2b34e` 发布候选按同样文件清单独立构建两次，均为 1,611,153 字节，226 个源文件逐项核对。SHA-256 `3b4048d5d597dc586ef172df3452f6c257730bb42fd64e0fc9c1fb8878877f49`。由该 ZIP 解出的原样源代码在 SDK 0.1.8 的两个本机进程实跑。原应用请求和 Matbench campaign 状态相同，SQLite 哈希 `4c3c113b637840eba42b4730b874df7c12c9144ab4637a2d12f234ecfb5a7ab3` 保持，新增试验和拟合均为 0。新版候选及回执在 `runs/continuous-20261123-second/p4-final-release-8a2b34e/`。 [同安装的四类工作台入口](p4-multidomain-handoff-20261123.md)

`7c36baa` 版本的运行 ZIP SHA-256 为 `58399ca96769a5656311481317b1e49263a69508c5909b662e2ca317b340b85d`，两次构建逐字节相同，226 个源文件均核对。SDK 0.1.8 从该包分别启动两个本机进程。相同的原应用请求和状态返回同一个 campaign，SQLite SHA-256 `db4ac32acce574e9a016af3f9fede581de82cc4219b04bf27e7ab2f2019bb3a3`。新增试验和拟合均为 0。工作台拷贝安装后回读四个项目，并由最新 CLI 在关闭 OKS 的情况下读回同一个 Matbench 原批次，全档、账本和用量保持。 [本机复跑命令](../../../README.md)
