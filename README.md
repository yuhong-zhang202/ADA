# ADA

Agent Data Readiness Agent.

已建立开发环境及B最小只读链路；其余完整产品流程未实现，不表示ADA整体可用。

开发采用 CPython 3.12.13 与 uv 0.11.18。从真实 Git checkout 的根目录执行：

```sh
uv sync --locked --python 3.12.13 --group dev
.venv/bin/python -m pytest -q
sh scripts/get_enterprise_data.sh
```

首次安装需访问官方 Python 分发与 PyPI；下载脚本仅获取固定版本 Enterprise-Bench 核心数据，不启动服务、模型或付费评估。数据留在被忽略的 `.local/`，不要用 `git add -f` 上传。

MaDI限定本地配对读取：`.venv/bin/python testbed/madi_bench/inspect_pair.py .local/data/madi-bench/companies-base --download`。仅适用已核对的官方基准下载／评估用途，不授权再分发、训练／微调、公开数据演示或商用；输出仅标识、数量与哈希。脚本不覆盖已有文件，空间不足时停止，不清理用户文件。

详见 [开发入口与实际验证](docs/DEVELOPMENT.md)、[数据来源及权利边界](docs/DATA_SOURCES.md)、[当前阶段](docs/CURRENT_SPRINT.md)。Docker小容器及MaDI限定配对读取已实际通过，不代表沙盒安全或统一开放许可。A已验收合并，B已启动、未验收，C未启动。

## B：最小只读运行链路

工程最小链路与两模型60轮主测已记录，审查修正后成功18/30与6/30，未宣布模型合格或B验收；见[比较报告](docs/reports/local_model_comparison.md)。

A已经验收并经PR #6合并；当前B尚待自身审查／验收，不是完整ADA。实际起始main为`5a80ed69b3da77da3c5f574eb1b61679fb8ae717`。安装后可使用`ada`或`python -m ada.cli`，输入显式需求JSON及获准表JSON；例如`python -m ada.cli requirement.json source.json --model qwen3.5:4b-q4_K_M`。不会自动下载、调用云端或访问评估答案。

任务上下文→本地模型动作建议→程序门控→schema/profile/relationship只读统计→SQLite与证据文件→独立条件检查→结构化输出。条件不满足保留问题、不直接判最终BLOCKED；模型对结果的assessment不签发验收。没有任意SQL／shell、源写入、沙盒修复或C恢复实现。

范围、输入契约、故障、采样、预算与比较入口见[ B协议](docs/B_PROTOCOL.md)。软件测试与真实模型评估分开；权重、源投影、原始响应和运行数据库只在`.local/`。两候选不能同时加载，调用只限回环；未授权付费／云端fallback、合并B、关闭#4或启动C。


Gate A 制造业路线与运行入口：见 [运行说明](docs/GATE_A.md) 和 [当前状态](docs/GATE_A_WORKLOG.md)。`python -m ada.cli gate-a --help`。实现、测试、真实模型运行与负责人验收分开记录；不以历史 B/C 工程通过代表 Gate A 完成。

Gate A 已批准的局部修复恢复入口与独立审查操作见 [恢复执行记录](docs/GATE_A_RECOVERY_EXECUTION.md)。付费窗口单独有限授权，运行命令不会创建新账本或自动续轮。绑定原失败响应的最新有限接续见[执行记录](docs/GATE_A_BOUND_REFERENCE_RECOVERY_EXECUTION.md)。
