# Issue #5：C1/C2 工程自检记录（2026-10-12，待专门 Review／负责人验收）

基线 `origin/main` `138e6999269303ca95df65b8730d227e48fa8729`。环境：Apple M3 8 GiB；运行前数据卷约 5.1 GiB 可用、`memory_pressure -Q` 报 40% 空闲；既有 Colima `a`（1 CPU／2 GiB，原镜像缓存）启动，未创建新 VM、下载镜像或动其他 profile。使用已存在的 Python 3.12.13 开发环境、确定性 Mock Model 与 `synthetic_orders`；无云端／付费模型调用。最终运行提交及完整回归结果在 PR 第 4 栏补记。

## C1：真实新进程恢复

复现：在本任务工作树设置 `PYTHONPATH=src`，用 Python 3.12 执行 `scripts/c1_recovery_evidence.py --root <新的本地目录>`；或运行 `pytest -q tests/integration/test_c1_recovery.py`。脚本实际创建三个独立 Python 进程：保存等待、继续、重复继续。本次收据及 SQLite／产物在 `.local/issue5-c1-second-review-20261012/`，不提交原始内容。

观察：Run `24b178f0dadb40be9beebd465c765919`，Requirement `req-c1`，Evidence `0c40b177320b4c2e87a95b33d9996e96`；原 Evidence SHA-256 `121ac33a34b53a8b944254394ae3f013235b1b8756df8b4be3b77f9cf4ae94a1`，继续后产物 SHA-256 `c700c532092bc57b082ee098b37f92b38795376fb7fb3a1688ec4bfac4f592fa`。重复继续后两哈希未变，执行意图、Mock 调用、**产物验证**各一次；Requirement Acceptance 为零，状态返回 `INVESTIGATING`，不因收据完成签发业务 PASS。17 个 C1 相关测试另覆盖产物验证后状态未写、后续生命周期不可倒退及恶意父目录符号链接不越界等边界。结果计入下方完整回归；不确定执行没有自动重做或验收。

边界：这是同代码版本、单 Requirement、可核对的合成文件动作；不是任意外部副作用的 exactly-once 保证。C1 的当前权限／批准输入是受控模拟，尚未接正式身份与批准服务。LangGraph 组织继续节点，SQLite 事件与 Manifest 支持重建；没有宣称完整 LangGraph checkpoint 或任意版本升级恢复。

## C2：真实受限 Docker

复现：使用既有 Colima `a` 的 `DOCKER_HOST=unix://$HOME/.colima/a/docker.sock`，设置 `PYTHONPATH=src`，执行 `scripts/c2_sandbox_probe.py --root <新的本地目录>`。本次导出产物保存在 `.local/issue5-c2-third-review-20261012/`。镜像是本地缓存的 `alpine@sha256:5291449c3df73caf6ed85e649dec1b9e818b39a5d8c871e97afc13e9cd5e8fa8`，`--pull never`。由于原 Colima 不共享宿主目录，程序为每次尝试创建只读输入 volume 与 **8 MiB tmpfs 总量上限**的输出 volume；受控助手注入唯一合成文件、只导出固定小文件。受控 seed 助手仅为准备输入使用 root；**生成程序本身**为 UID/GID 65534、无能力、禁止提权。受控 holder 在工作进程退出后短暂保留 tmpfs 供外部导出。

本轮 6 次独立尝试实测：正常读取合成数据并生成 `C2_SYNTHETIC_V1` 产物；源写入失败且宿主源 SHA-256 `fff247b86c892ecd990a27d35455b6b9ecc2a71908404dc64d38f8485d234b02` 未变；未挂载的假凭据哨兵、运行数据库、仓库和 Docker socket 不可见；`../input` 写入及链接产物不能越界／通过导出；容器内没有 `eth0`，向保留测试地址和宿主模型端口的实际连接均失败。容器内 `df` 显示输出文件系统 8.0 MiB；`docker inspect` 核对 `--network none`、只读根、非 root、cap drop、no-new-privileges、32 PID、0.25 CPU、64 MiB、单文件上限 1 MiB。睡眠任务触发限时停止，受控噪声输出触发非超时客户端异常，二者均强制清理；退出后同前缀容器与临时 volume 均为 0。外部验证器只在容器成功退出后接受固定 JSON 合同，产物 SHA-256 `1963de71803df1ba927fe632ff3a71760a08658a09ea6b0b888a3e43bc7fe260`。`tests/unit/test_c2_artifacts.py` 另覆盖路径穿越、符号链接、部分合同、链接输入、失败／超时产物拒绝。

这证明当前合成数据 MVP 的所测边界；未证明任意恶意代码或企业敏感数据安全。容器执行成功不自行签发验收。每次尝试目录独立，`.local/` 中保留本次导出产物与容器日志；临时 Docker volume 在导出后清理，旧的本地产物未被后续尝试覆盖。

第二轮审查后加强了非超时分支断言：噪声尝试实际 `exit_code=1`、`timed_out=false`，64 KiB 本地日志达到上限；结束时再核对同前缀容器／volume 为零。第三轮审查指出 `preexec_fn` 在测试线程中可能死锁；已改为固定 `/bin/sh` 包装器在 `exec docker` 前设置文件上限，不运行 Python 子进程钩子。相同六次 Docker 测试再次通过，普通超时不误算为非超时清理成功。

测试后确认 `ada-c2-` 前缀容器和 volume 均为 0；随后停止既有 Colima `a`，恢复开工前 Stopped 状态，磁盘／镜像均保留。

## 集成回归与历史 Freeze

`PYTHONPATH=src <既有 Python 3.12.13 venv>/bin/python -m pytest -q`：**307 passed**。期间曾将 Proposal 转换放入冻结 B 文件，触发历史 B Freeze 哈希测试失败；已撤回对 `src/ada/agent/orchestrator.py` 和 `src/ada/state/store.py` 的变更，把新能力放到新增模块。复测 307/307 通过，历史 Freeze、GT、Schema、evaluator 均未改动。`git diff --check` 无错误。此为软件自检，不是模型资格或产品端到端验收。
