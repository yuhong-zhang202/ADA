# Linux 云环境沙盒开发

本入口用于任务独占的 Linux/x86_64 云环境，使用平台托管 Docker daemon。不要将命令用于其他项目共享的 daemon。原有 Colima `ada` 和 ARM64 默认参数保留；云环境必须显式选择 `linux/amd64`，并使用已缓存的同架构镜像。

## 安装与连接

在仓库根目录使用 Python 3.12.13、uv 0.11.18，执行 `uv sync --locked --python 3.12.13 --group dev`。本仓库云设置使用 `/workspace/ADA`，也可在其他真实 checkout 根目录执行以下命令。

先清除会重定向 daemon 的上下文/TLS选择器，保留 Docker 配置和平台代理/CA：
```sh
unset DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
export DOCKER_HOST=unix:///var/run/docker.sock
docker --host="$DOCKER_HOST" info --format '{{.ServerVersion}} {{.OSType}} {{.Architecture}}'
docker --host="$DOCKER_HOST" pull --platform linux/amd64 alpine@sha256:3e9b4b680bfc9fb5269227cffbd6d42be39fbf7c0b908123913864aa4447e764
```

此 amd64 manifest 是原有固定 Alpine index `sha256:5291449c3df73caf6ed85e649dec1b9e818b39a5d8c871e97afc13e9cd5e8fa8` 的子项，经官方 Docker Registry 读取确认。使用架构专属 digest，避免 classic Docker image store 中同一 index 已缓存 ARM64 时无法覆盖。Docker 下载保留 digest 验证；运行时仍为 `--pull never`，不自动下载或切换镜像。

## 实际沙盒检查

两条命令顺序执行；探针会检查 `ada-c2-` 前缀资源，因此不能与其他 ADA 沙盒任务并行。C3 输出目录必须不存在，复跑请选择新的目录。

```sh
.venv/bin/python scripts/c2_sandbox_probe.py --platform linux/amd64 \
  --image alpine@sha256:3e9b4b680bfc9fb5269227cffbd6d42be39fbf7c0b908123913864aa4447e764

.venv/bin/python scripts/c3_docker_key_probe.py \
  --docker-scope managed-cloud --docker-host unix:///var/run/docker.sock \
  --platform linux/amd64 \
  --image alpine@sha256:3e9b4b680bfc9fb5269227cffbd6d42be39fbf7c0b908123913864aa4447e764 \
  --root .local/cloud-sandbox/c3-new

.venv/bin/python -m pytest -q
```

`SandboxRunner(..., platform="linux/amd64", image=...)` 也可供开发代码显式调用。平台参数仅接受 `linux/arm64` 和 `linux/amd64`，统一应用于输入准备、持有输出、执行和导出容器。原有权限、网络、文件和资源限制不变。

`--docker-scope managed-cloud` 是调用方显式选择本任务 daemon，不是根据路径证明服务器所有权。它仅接受 `/run/docker.sock` 或标准别名 `/var/run/docker.sock`，解析后必须为 `/run/docker.sock`；拒绝其他 Unix 路径、TCP 和符号链接重定向。默认 `colima-ada` 仍仅接受原有专用路径。容器不会挂载 Docker socket。Docker 客户端保留平台配置/registry认证；实际探针检查传入客户端与容器的两个 API Key 变量均不存在。

## 本次验证记录（2026-10-23）

基线 `0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`；用户在云环境设置后明确要求解决沙盒兼容问题。运行环境为 Linux/x86_64、Docker 28.4.0、Python 3.12.13。此为作者实测，不代表专门 Review、业务 Acceptance 或阶段验收。

- C2 真实 Docker：6 次隔离尝试通过；包括合成输入读回、源只读、宿主资源不可见、无网络、路径/链接边界、资源上限与超时、异常客户端清理、8 MiB 总输出限制和容器外产物验证。
- C3 真实 Docker：17 次 CLI 环境审计均无合成 API Key，容器无 Key/宿主 socket、仅回环网络；输入/读回 SHA-256 一致，退出码 0，无超时，剩余 ADA 容器和卷均为 0。
- `.venv/bin/python -m pytest -q`：431 passed，0 failed/skipped（44.78 秒）；两架构命令构造、非法平台拒绝、云 socket 显式选择与重定向拒绝均有测试。ARM64 真实容器本次未运行。
- 本地证据在 `.local/cloud-sandbox/c2/` 和 `.local/cloud-sandbox/c3/summary.json`；这些合成产物不提交。没有真实模型请求、付费评估或企业源数据写入。

云任务已隔离，复用已有 checkout；除非用户明确要求，不创建 worktree。平台 daemon 由平台启动；非 root 任务不自行启动第二个 daemon。发布快照不保留活动进程，后续任务应重新检查 daemon，并按需运行上述探针。

