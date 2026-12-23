# ADA

Agent Data Readiness Agent（智能体数据就绪助手）检查业务数据能否支撑目标智能体完成任务。例如，要判断一张制造业订单能否按时发货，ADA 会检查订单、库存、质检和发运记录能否提供足够依据。缺少关键凭证时，结果保留为未知。

**Gate A 尚未通过，正式盲测为 0/23，第 24 案未启动。** 截至 2026 年 12 月 23 日，最小只读链路已验收并合并，云端模型已在合成数据上完成真实联调。当前重点是让 ADA 收到审核意见后自行补证、重新派工、复验并交付。第四阶段首批 17 份开发任务中，1 份进入完整覆盖审核，尚无一份走到最终交付。 [当前阶段](docs/CURRENT_SPRINT.md) · [开发彩排复盘](docs/reports/ada_phase4_20261223.md) · [Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-7990934911)

## 可演示的内容

- **现场运行最小只读链路。** 准备自造小表、明确的检查条件和本地 Ollama 模型。模型提出检查动作，程序按权限读取获准的表，将证据写入 SQLite 和本地文件，再检查条件并输出结果。这个入口只连接本地 Ollama。
- **复核历史沙盒产物。** A9 开发案例曾用受限 Docker 在合成订单和库存数据上生成 6 条编码映射和 25 行视图。可以用脱敏摘要展示源表校验、修复前 26/34、修复后 34/34，以及错码、重复行、改数量等负例如何被拦截。原运行有工程干预，现场复核使用原机归档。 [演示记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-7921918259)
- **查看云端联调记录。** 已验证真实模型提交动作、程序校验、合成回执核对和跨进程恢复。该次联调未执行业务验收。 [联调收据](docs/reports/c3_issue26_live_20261012.md)

Gate A 还需要一份新案例，在同一个冻结版本上从说明书生成需求，经只读调查、必要澄清、隔离修复到独立验收和最终报告，全程无需工程人员代办或临时改代码。之后还需最终版本的专门审查、云端复核和负责人验收。 [验收条件](https://github.com/yuhong-zhang202/ADA/issues/30)

## 开发与本地只读入口

开发采用 CPython 3.12.13 与 uv 0.11.18。从真实 Git checkout 的根目录执行：

```sh
uv sync --locked --python 3.12.13 --group dev
.venv/bin/python -m pytest -q
sh scripts/get_enterprise_data.sh
```

首次安装需访问官方 Python 分发与 PyPI；下载脚本仅获取固定版本 Enterprise-Bench 核心数据，不启动服务、模型或付费评估。数据留在被忽略的 `.local/`，不要用 `git add -f` 上传。

MaDI限定本地配对读取：`.venv/bin/python testbed/madi_bench/inspect_pair.py .local/data/madi-bench/companies-base --download`。仅适用已核对的官方基准下载／评估用途，不授权再分发、训练／微调、公开数据演示或商用；输出仅标识、数量与哈希。脚本不覆盖已有文件，空间不足时停止，不清理用户文件。

安装后先启动本地 Ollama 并准备指定模型。使用 `ada` 或 `python -m ada.cli`，显式传入需求和获准的数据表：

```sh
python -m ada.cli requirement.json source.json --model qwen3.5:4b-q4_K_M
```

[开发环境](docs/DEVELOPMENT.md) · [数据来源及使用边界](docs/DATA_SOURCES.md) · [只读链路协议](docs/B_PROTOCOL.md) · [历史模型比较](docs/reports/local_model_comparison.md)
