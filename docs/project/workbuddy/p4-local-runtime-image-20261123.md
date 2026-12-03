# 运行包与本机 Docker SDK 恢复验证

固定提交 `a8ef6eb38d2e97f9649a9fc7b109b255a1c748d7` 由现有打包器独立构建两次，ZIP 逐字节一致。档案 1,598,422 字节，共 226 项，其中 225 项逐项与 Git 原文件核对。研究数据文件只有已注明 CC BY 4.0 的 8,836 字节 Matbench steels 快照，附数据来源和前端第三方许可证。ZIP SHA-256 为 `67ba8ee165f745ad330563001e0f9310541f91a58482f9d2c92a1d2b9f503f53`。 [打包入口](../../../scripts/build_runtime_bundle.py) · [数据许可](../../../src/autoresearch/data/README.md)

## 镜像与实际请求

原封包 Dockerfile 的本机构建停在运行依赖安装。容器访问 PyPI 时，证书校验返回 `self-signed certificate in certificate chain`。随后从主机用相同依赖锁取得 wheel；本机临时 Dockerfile 只替换了两条 pip 安装命令的来源，通过只读 wheelhouse 构建上下文和 `--no-index` 安装。镜像成功以 `--network=none` 构建。原始 ZIP 和仓库 Dockerfile 的字节保持一致。

| 项目 | 实际记录 |
| --- | --- |
| OCI 镜像 | `sha256:6d9fabe954eae04705fb985f3e043e3d66a396b9165a9e9d0936643e75adad55` |
| 本机镜像平台与大小 | Linux amd64，525,012,814 字节 |
| 基础镜像索引 | Python 3.12 slim，`sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b` |
| 实际运行时 | Python 3.12.16，AgentArts SDK 0.1.8，NumPy 2.5.4，SciPy 1.18.1，scikit-learn 1.9.1 |
| 进程与网络 | 用户 `research`，UID 10001，两个容器均用 `--network none`，SDK 只监听容器内 `127.0.0.1:8080` |
| 两个容器共用的项目 | `9ae7e98828754fb9aa4d47d0d21104fd` |
| 两次相同的 SQLite SHA-256 | `56514929a636dd8b01477cf702bc4ab3f525ba57d0a62928d0f0bc124f94b80a` |

两个容器先后从同一镜像启动，共用一个私有数据卷。每次均经 SDK `/ping` 和 `/invocations` 实际创建或重放 Matbench campaign，再读回项目。两个传输请求 ID 不同，原应用请求 ID、创建结果、项目状态和存储哈希一致。拟合与计费调用均为零，平台 Trace 验证字段为 false。仓库中的验证脚本在第三个容器复查原项目，得到同一状态和哈希。

当前 Docker builder 只列出 amd64 平台，主机未发现 aarch64 用户态模拟注册。赛题要求的 ARM64 镜像、SWR 发布和 AgentArts 在线调用仍待独立验收。本机恢复镜像采用同一源包和锁文件，离线安装方法需在目标构建器重新验证。 [赛题交付与平台要求](../../research/submission-plan-20261130.md)

## 本机命令

从具有指定提交的工作区运行。打包和装依赖的输入全部保留在本地目录。

```bash
release="$(pwd)/runs/p4-runtime-a8ef6eb"
mkdir -p "$release"/{src,context,wheelhouse}
git archive a8ef6eb38d2e97f9649a9fc7b109b255a1c748d7 | tar -x -C "$release/src"
PYTHONPATH="$release/src/scripts" python -B - "$release" <<'PY'
from pathlib import Path
import sys
from build_runtime_bundle import build_bundle
from zipfile import ZipFile
root = Path(sys.argv[1])
first = root / "runtime-a.zip"
second = root / "runtime-b.zip"
build_bundle(root / "src", first)
build_bundle(root / "src", second)
assert first.read_bytes() == second.read_bytes()
with ZipFile(first) as archive:
    archive.extractall(root / "context")
PY
docker pull --platform linux/amd64 python:3.12-slim
uv venv --seed --python 3.12.14 --no-project "$release/wheel-prep"
"$release/wheel-prep/bin/python" -m pip download --only-binary=:all: \
  --dest "$release/wheelhouse" -r "$release/context/requirements-runtime.lock" \
  setuptools==84.2.1 wheel==0.48.0 packaging==26.3 pyasn1==0.6.3
sha256sum "$release"/wheelhouse/*.whl > "$release/wheelhouse-sha256.txt"
python -B - "$release" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
native = (root / "context/Dockerfile").read_text()
prefix = "RUN python -m pip install --no-cache-dir"
offline = ("RUN --mount=type=bind,from=wheelhouse,target=/wheelhouse "
           "python -m pip install --no-cache-dir --no-index --find-links=/wheelhouse")
assert native.count(prefix) == 2
(root / "Dockerfile.offline").write_text(native.replace(prefix, offline))
PY
docker build --platform linux/amd64 --pull=false --network=none --progress=plain \
  --build-context "wheelhouse=$release/wheelhouse" -f "$release/Dockerfile.offline" \
  --tag autoresearch-local-smoke:a8ef6eb "$release/context"
```

使用预先选定的新数据卷名称，保留原会话的创建和读取结果。

```bash
docker volume create "$RUNTIME_TEST_VOLUME"
for stage in first replay; do
  container="p4-local-sdk-$stage"
  docker run --rm --detach --name "$container" --network none \
    --env AUTORESEARCH_BIND_HOST=127.0.0.1 \
    --mount "source=$RUNTIME_TEST_VOLUME,target=/var/lib/autoresearch" \
    autoresearch-local-smoke:a8ef6eb
  docker exec -i "$container" python -B - "$stage" < scripts/verify_p4_local_sdk.py > "$release/$stage-sdk.json"
  docker stop "$container"
done
python -B - "$release" <<'PY'
import json
from pathlib import Path
import sys
root = Path(sys.argv[1])
first, second = (json.loads((root / (stage + "-sdk.json")).read_bytes()) for stage in ("first", "replay"))
assert first["create"]["result"] == second["create"]["result"]
assert first["status"]["result"] == second["status"]["result"]
assert first["state_sha256s"] == second["state_sha256s"]
PY
```

云端实跑目录为 `/workspace/scratch/p4-local-runtime-image/`。原始构建失败日志、离线构建日志、62 份 wheel 的哈希清单、运行包核对和两次 SDK 回执均在 `verification/` 下。恢复核对回执 `sdk-restart-verification.json` 的 SHA-256 为 `067ced7b808fc6585dca3e1dabd3d9b54df3cbe265063c598eb8ec22742b3ff9`。
