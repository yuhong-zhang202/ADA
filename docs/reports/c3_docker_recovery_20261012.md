# Issue #26｜ADA Docker 恢复与 C3 密钥过滤实测

**结论（2026-10-12）：** ADA 专用 Docker 环境已恢复；PR #23 新增的 CLI 环境白名单已用真实受限容器补证。只使用合成 Key 哨兵，没有发送模型 API 请求或使用真实密钥。此结果把 Issue #26 先前的 Docker `BLOCKED` 更新为**本项实测通过**；不改变 Requirement 业务 Acceptance 或生产模型资格状态。

## 事前资源与环境

- 基线 `origin/main` `f77f22c`，其中 PR #27/#28 已由负责人合并。恢复前宿主磁盘约 43 GiB 可用，8 GiB 内存系统报告约 31% 可用；默认 Docker daemon 不可达。旧 `.colima/ada` 与 `.colima/a` 只有配置，没有 VM 或可访问的镜像；唯一存活的 VM 是其他项目已停止的 `memory-pilot`，本轮没有启动或改动它。
- 以既有 `ada` 配置名创建专用小实例：macOS VZ、1 CPU、1.5 GiB 内存、6 GiB 根盘和数据盘、Docker runtime；启动时 `--mount none --activate=false --save-config=false`，不挂载宿主目录、不改默认 Docker context。Colima 下载的基础映像本地缓存约 320 MiB；随后只拉取代码固定的 Alpine digest `sha256:5291449c3df73caf6ed85e649dec1b9e818b39a5d8c871e97afc13e9cd5e8fa8`，Docker 显示镜像大小 13.4 MB。测试后磁盘约 42 GiB 可用、系统报告约 31% 可用内存；ADA VM 保持运行，`memory-pilot` 仍停止、默认 context 仍未切换。
- 本机受限 shell 内的 `colima list` 曾把新实例误报为 `Broken` 且拒绝访问 socket；在获准的宿主执行环境中，`colima status -p ada`、Docker daemon 查询和真实测试均确认 `Running`。因此运行状态以宿主查询及实际容器行为为准。

## 固定代码后的真实测试

最终执行代码提交：`afcd79dbf6289bc08d0421658854041c15f03625`。该提交将 Docker socket 限定为本机非符号链接的 `.colima/ada/docker.sock`，移除继承的 Docker context/配置覆盖，并要求容器内只有回环网络接口。从该提交以全新目录运行，并故意设置一个无效的继承 Docker context：

```bash
env -u DASHSCOPE_API_KEY -u OPENAI_API_KEY \
  DOCKER_CONTEXT=nonexistent-probe-context PYTHONPATH=src \
  <项目 Python 3.12 venv>/bin/python scripts/c3_docker_key_probe.py \
  --docker-host unix://<用户目录>/.colima/ada/docker.sock \
  --root .local/issue26_docker_recovery_20261012/attempt5
```

脚本先把两个 API Key 变量置为**假哨兵**，再通过真实 `SandboxRunner` 执行；包装器逐次检查 Docker CLI 进程环境，受限容器自己检查 Key 变量、Docker socket 和网络接口。容器输入只有 `synthetic_orders`，不接触企业数据。观测：

| 检查 | 结果 |
| --- | --- |
| Docker CLI 环境 | 17 次调用全部 `ABSENT`，没有传入 `DASHSCOPE_API_KEY` 或 `OPENAI_API_KEY` |
| 受限容器 | 两个 Key 变量与 Docker socket 均不可见；`/proc/net/dev` 仅有回环接口 `lo`，网络状态 `NETWORK_NONE` |
| 合成输入与退出 | 读回 SHA-256 与输入同为 `6cfb853151b93c583711553883ccf313bc944bcc0d5b26030a9712c33d354652`；退出码 0，未超时 |
| 清理 | 同前缀剩余容器 0、volume 0；宿主独立查询 `docker ps -a` 与 `docker volume ls` 也为空 |

可审查的[脱敏收据](c3_docker_key_probe_receipt_20261012.json)包含 17 条 CLI 审计值、容器观察值与文件哈希，收据自身 SHA-256 为 `79dafa301a18485a325a2d23d5592f701d76d7fdff710c6251f381539fcfd9a5`。本地原始摘要 `.local/issue26_docker_recovery_20261012/attempt5/summary.json` 的 SHA-256 为 `b8ff8ee5782cc7e823d9172f21dd7eeb6a1193fe6a72802fe31c7374d8db8836`；完整尝试日志及输出仅在 Git 忽略目录。脱敏收据是作者观测记录，远端审查者可检查其内容与执行脚本，不能凭它独立重放物理 Docker 过程；需要在本机核原始文件或重跑。检查本地证据和 Git 差异均未含当前真实 `DASHSCOPE_API_KEY` 字节。把 `--docker-host` 指向其他项目 `memory-pilot` 的负例在创建目录或调用 Docker 前返回 `ADA_DOCKER_SOCKET_REQUIRED`；新增离线测试证实父目录符号链接重定向也被拒绝。相关回归：`PYTHONPATH=src <项目 venv>/bin/python -m pytest -q tests/unit/test_c3_sandbox_boundary.py tests/unit/test_c2_artifacts.py` → **5 passed**；`git diff --check` 通过。真实测试与 Mock 测试分开记录。此前 `attempt2`、`attempt4` 保留在本地，最终结论以增强检查后的 `attempt5` 为准。

本轮只补证**新增密钥过滤**及伴随的无网络、无 socket、清理行为，没有重新宣称旧 C2 全套六次隔离实验被重新执行。真实模型 Proposal 的历史批次、费用和授权证据限制不变；Requirement 业务 Acceptance 仍未执行，生产模型资格仍未通过。ADA VM 留作本项目后续受控使用，不启动产品 Gate A。
