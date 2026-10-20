# Gate A 运行与证据边界

授权和验收条件：[Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30)。本轮不是目标 Agent 开发，模型没有 PASS/FIXED 或生产写入权。

## 获取与准备

使用锁定 Python 3.12 环境（`uv sync --locked --group dev`），然后：

```sh
PYTHONPATH=. python testbed/manufacturing/acquire.py .local/gate-a/source
PYTHONPATH=. python testbed/manufacturing/prepare.py .local/gate-a/environment --source .local/gate-a/source
```

只取 3 份已固定官方哈希的必要文件。原始文件只读、Git 忽略。`sources/` 为受控可发现数据；`evaluation/` 是离线来源链与真值，ADA 和模拟负责人不能读取。缺失的制造资料明确模拟。`--variant missing|ambiguous` 只用于负例，不改主例或真值标准。

## 调用前冻结与正式运行

代码必须干净且已提交；首次运行前复核官方价格、授权、Docker、数据许可、源哈希、出站白名单和预算。`PLAN` 固定 3 runs/72 calls/¥10，所有角色与重跑共用，未知计费停新调用。总账路径由 `git --git-common-dir` 定位，不提供 CLI 重置／替代路径。每个 run 固定完整源/说明书/条件/模型/代码 Manifest。

在同一 shell 加载凭据并启动；不打印文件或完整环境：

```sh
set +x
source "$HOME/.config/ada/dashscope.env"
PYTHONPATH=src python -m ada.cli gate-a --environment .local/gate-a/environment
# 上一命令只作零调用前置检查；检查通过后正式运行：
PYTHONPATH=src python -m ada.cli gate-a --environment .local/gate-a/environment --execute
```

凭据只存在宿主进程；Docker CLI 通过白名单新环境启动，无 API Key。使用 ADA 专用 socket、固定 Alpine digest，无网络、非 root、只读输入、8 MiB 输出卷、资源与时间上限。模型提议基于权威源的 identity view，host Gate 批准后运行固定通用变换，不执行模型任意宿主代码。

同代码/依赖/源/条件/授权版本下 `--resume RUN_ID --execute` 可继续一致检查点。已结算请求按相同 ID 重放不重发；已完成 run 只读返回；沙盒执行是否完成不明时拒绝重做并保留半成品。输入/批准改变拒绝旧恢复，技术修复需新 run/Manifest，保留旧证据，阶段预算不重置。

## 软件测试、真实容器和模型评估分开

```sh
PYTHONPATH=src:. python -m pytest -q tests/unit/test_gate_a.py tests/integration/test_gate_a_route.py
PYTHONPATH=src:. python scripts/gate_a_docker_probe.py --environment .local/gate-a/environment --output .local/gate-a/docker-probe
```

测试中的 scripted model / deterministic owner 明确是替身，不能证明自主调查质量。Docker probe 实际变换和外部验收，但调用方仍为确定性程序，不能冒充真实 LLM E2E。正式结果只从 `acceptance` 的实际数据检查生成；语言模型的解释或负责人自然语言不能签发通过。当前未评估能力保持 coverage 状态，不计作数据缺失。

正式运行产物留在 `.local/gate-a/runs/RUN_ID/`：SQLite checkpoint/events、获准输入、独立 sandbox attempts、before/after acceptance、report。报告不能替代原产物，源/条件与产物哈希用于指定版本复核。历史失败和不明费用保留，费用是按量估算，平台账单另核。

交付前对全部 GA-AC-01～10 分项报告、提交六栏 PR 并完成专门 Review；不自动合并或关闭。单次闭环不代表稳定性或生产资格。
