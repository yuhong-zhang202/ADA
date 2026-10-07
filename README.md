# ADA

Agent Data Readiness Agent.

产品业务模块仍为空；当前分支只准备开发环境与数据入口，不表示业务功能已实现。

开发采用 CPython 3.12.13 与 uv 0.11.18。从真实 Git checkout 的根目录执行：

```sh
uv sync --locked --python 3.12.13 --group dev
.venv/bin/python -m pytest -q
sh scripts/get_enterprise_data.sh
```

首次安装需访问官方 Python 分发与 PyPI；下载脚本仅获取固定版本 Enterprise-Bench 核心数据，不启动服务、模型或付费评估。数据留在被忽略的 `.local/`，不要用 `git add -f` 上传。

MaDI限定本地配对读取：`.venv/bin/python testbed/madi_bench/inspect_pair.py .local/data/madi-bench/companies-base --download`。仅适用已核对的官方基准下载／评估用途，不授权再分发、训练／微调、公开数据演示或商用；输出仅标识、数量与哈希。脚本不覆盖已有文件，空间不足时停止，不清理用户文件。

详见 [开发入口与实际验证](docs/DEVELOPMENT.md)、[数据来源及权利边界](docs/DATA_SOURCES.md)、[当前阶段](docs/CURRENT_SPRINT.md)。Docker小容器及MaDI限定配对读取已实际通过，不代表沙盒安全、模型能力或统一开放许可。A待审查／验收，B/C未启动。
