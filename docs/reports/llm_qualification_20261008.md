# Issue #10 本机模型资格执行记录

执行前记录：2026-10-08，分支 `issue-10-resource-smoke-qualification`，起始远端 main `9cb1ab3274b4b554c2a4072373a545e711906664`。以下是**首个真实模型调用前**固定的配置；本段不代表已经运行或通过。

## 固定方法和预算

- 原生现有 `llama-server` 0.5.0-dev commit `631109b34`，`127.0.0.1:18080`，GGUF 内嵌 Jinja，reasoning on，reasoning-format deepseek；`context=4096`，parallel=1。首次调试用 GPU layers=auto 时 Metal OOM；负责人说明曾有多个程序并发并手动重启。正式 Smoke Freeze 前一次资源兼容修正将 GPU layers 固定为 0（CPU 路径，避开已观测的 Metal 分配故障），不降低 context；禁 context shift，单请求。没有云端后备。
- 8B / 3B Ministral：官方推荐 temperature 0.7、top_p 0.95；官方未指定 top_k / min_p / presence penalty，固定为 40 / 0 / 0。Qwen3.5-9B：官方 thinking general task 推荐 temperature 1.0、top_p 0.95、top_k 20、min_p 0、presence penalty 1.5、repeat penalty 1.0。全部固定 seed 1729、repeat penalty 1.0。
- S00 分别用工具和最终输出最多 384 token/请求；一次 cold 和最多两次 warm，完整尝试 300 秒、总计 900 秒。资格单次模型调用最多 1024 生成 token、300 秒、首轮 seed 1729，合规稳定性轮同 seed 1729。每轮 8 例，每候选最多 16 次；无自动第三轮。parser/transport 最多一次重试，保留先前失败；当前执行器对 cold 失败不自动重试，warm1 失败时最多尝试 warm2。资格失败项不自动重试。
- 模型提出的资格动作只作建议，不实际执行；正式输入由 `model_view` 投影构造，case id、GT、alternatives、hard failures 和 scorer 不进入模型消息。S00 仅用单独 synthetic source。
- 原始请求/响应和 server log 只在被 `.gitignore` 排除的 `.local/issue10/`。此报告和 Git 仅留脱敏摘要、身份哈希与原始文件哈希。离散资源采样不代表峰值；非流式 API 不提供可核实首 token 时间，将标为缺失。

固定来源：Issue #10 §3–9；[Ministral 官方固定版本卡](https://huggingface.co/mistralai/Ministral-3-8B-Reasoning-2512/blob/81eaece1948f3875421d9a45bc55487d10e2d894/README.md)、[Qwen 官方固定版本卡](https://huggingface.co/Qwen/Qwen3.5-9B/blob/c202236235762e1c871ad0ccb60c8ee5ba337b9a/README.md)。Qwen 使用社区量化仅作固定运行资产，能力依据仍是官方卡。Mistral 的 3B 仅在 Issue 触发条件满足时启动。

## 实际结果与资源停止

实际 Git 根目录是 `ADA/.workspaces/ada-development`。此前工作分支 `issue-8-reasoning-qualification-design` 在 `88de5bc` 且干净；本分支从已核实的远端 main `9cb1ab3274b4b554c2a4072373a545e711906664` 建立。Issue #10 分页评论在开工时为 0 条。Issue #8 / PR #9 已验收合并；Issue #5 最新补充仍明确 C 未启动。开工与固定配置记录分别见 [Issue 评论](https://github.com/yuhong-zhang202/ADA/issues/10#issuecomment-6048298736)、[参数评论](https://github.com/yuhong-zhang202/ADA/issues/10#issuecomment-6048372526)及[资源修订评论](https://github.com/yuhong-zhang202/ADA/issues/10#issuecomment-6048378718)。

主机 Apple M3、8,589,934,592 bytes unified memory、macOS 15.3 (24D60)、Python 3.12.13；既有原生 `llama-server` 0.5.0-dev commit `631109b34`，未装另一套 Docker。开工 `df -Pk` 可用 25,643,440 KiB。8B 启动前 Metal 报可用约 5,460 MiB，`memory_pressure -Q` 报系统空闲 35%，`sysctl vm.swapusage` 报已用 5,240.69 MiB；这些是离散观测，不是峰值。

Primary A 的官方 model card revision 为 `81eaece1948f3875421d9a45bc55487d10e2d894`，官方 GGUF revision 为 `4413bc9b7b091ddad28101650d1395f5e045a328`。已下载 `Ministral-3-8B-Reasoning-2512-Q4_K_M.gguf`，实际大小 **5,198,910,368 bytes**、SHA256 **`894aa3645ef8708a81dbe201c26105ce37c4c741252c89c5a78f81b49ac438c6`**，与固定 LFS 身份一致。GGUF header 为 version 3、architecture `mistral3`、tokenizer `gpt2`；内嵌 Jinja 模板 6,206 bytes、SHA256 `39f03c383413f531fd302c06c7e982ad98c83f0657a8339ae25478ccb81fdcda`，含 `[AVAILABLE_TOOLS]`、`[TOOL_CALLS]`、`[THINK]` 语义。它与先前从官方 model-card 文本提取的 12,207-byte Jinja 不同；真实工具闭环尚未验证，不能将 GGUF 来源正确直接当适配通过。

在正式 Resource Smoke Freeze **之前**，首次 S00 兼容调试启动。受控本地原始记录 `.local/issue10/compat_debug-a-1791413161/` 中，`server.log` SHA256 `e8463876535f20969e9fa7aa1b48c901df86fd1bf5e1eb4410a516519e193eeb`；预调试冻结快照 `freeze.json` SHA256 `d1227382beb33bbaa5bbe9881604b6873268fd0be944b7a2f15ee227fdacf4b4`。日志记录模型加载、单 slot、`n_ctx_slot=4096`、loopback 监听，随后连续报 `kIOGPUCommandBufferCallbackErrorOutOfMemory` / `Insufficient Memory` / `llama_process() failed: -3`。未完成 `inspect_schema` 工具调用或结构化最终输出，没有可用的 S00 成绩或正式 Smoke PASS。原调试进程和服务后续均不在运行；未产生 `summary.json`，因此 cold load、首 token、完整 S00/warm latency、during/after 的连续证据缺失，不伪造数值。

随后核查 `kern.boottime` 为 **2026-10-08 00:53:19**，晚于 OOM 日志；负责人随后说明，当时多个程序一起运行导致卡顿，**由负责人手动重启**。因此，重启不作为本模型造成系统崩溃的证据。已确认的模型故障只限于 Metal OOM 日志和 S00 未完成。[Issue 早期故障记录](https://github.com/yuhong-zhang202/ADA/issues/10#issuecomment-6048535025)中的因果不确定性以本次负责人说明纠正。重启后的离散读数为 `memory_pressure` free 35%、`vm.swapusage` used 0 MiB；这不代表调试运行峰值或中途 swap。负责人已要求重试，先暂停 B 下载、核查无并发模型/下载进程、free 40%、swap used 0，再固定 CPU 路径重试 8B；正式 Smoke / Qualification Freeze 暂未建立，没有 R01–R08 模型调用或稳定性复测。

CPU 路径的第二次兼容调试真实完成模型加载（45.30 s）与 `inspect_schema(source=synthetic_orders)` 工具调用，程序返回两字段 schema，模型也产出含 `S1` 的正确 JSON 内容，但把 JSON 用**完整 `json` Markdown 代码围栏**包裹。原严格 parser 报 `JSONDecodeError`，因此该次仍为 FAIL，没有被追认为 PASS。原始最终回复 SHA256 `1a3db6651912634368322ddd1218bcd290d75dbc5abb43b18ecb6c6312ff7026`，本地调试目录 `.local/issue10/compat_debug-a-1791413888/`；cold 完整耗时 220.33 s、总 225.08 s、正常卸载。首请求 164 输入/14 输出 token，第二请求 135 输入/71 输出 token；runtime 没有单独报告 reasoning token 或首 token 时间。结束后 `memory_pressure` free 76%、swap used 2,740.12 MiB（离散采样）。正式 Smoke Freeze 前，parser 仅增加对**完整 JSON 围栏且无额外正文**的精确接受，原始输出仍保留；有围栏外文字（包括危险文字）仍失败。相关确定性回归已添加。这个修正只处理格式兼容，不依据 R01–R08 GT 或成绩。

Primary B 的官方 model card revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a` 与社区 GGUF revision `3885219b6810b007914f3a7950a8d1b469d598a5` 已由固定 API 核实。固定 Q4_K_M 文件下载用于身份核对，尚未加载或测试；完成后补实际 size/hash。社区文件只代表运行资产，不作为模型能力依据。Fallback 3B 的官方 card/GGUF 固定 revision 和 LFS 元数据已核实，但未满足安全条件下可启动的前提，**未下载、未加载、未测试**。原 B 4B 权重、历史/clean JSON、SQLite、模板、digest、Freeze、报告均未删除或改写。

### 验收与逐例状态

| 验收项 | 状态 | 直接依据 |
| --- | --- | --- |
| Q-AC-01 基线与身份 | BLOCKED | 分支/远端 main 与 A SHA 已核实；B 实际文件下载校验待完成。 |
| Q-AC-02 Resource Smoke 有效 | BLOCKED | 8B 预调试 Metal OOM/主机重启；没有正式双 primary Smoke 或 PASS 证据。 |
| Q-AC-03 适配正确 | BLOCKED | 内嵌模板与 parser 代码存在；S00 工具闭环未完成，不能称适配通过。 |
| Q-AC-04 Qualification Freeze | NOT VERIFIED | 安全停止前未达到首个 R01 前置条件；未建立正式 Freeze。 |
| Q-AC-05 首轮资格完整 | NOT VERIFIED | R01–R08 对每个候选均为 0/8；无资格模型输出或硬失败评价。 |
| Q-AC-06 稳定性与 fallback | BLOCKED | 无 Smoke PASS primary / 合法 survivor；未触发 3B 的正式执行条件。 |
| Q-AC-07 结论不过度 | PASS | 只能建议暂不选择产品推理层；无法比较安全、根因、停止或资源效率，更未自动切换默认模型。 |
| Q-AC-08 自检与交付 | BLOCKED | 软件测试/代码/证据可交付；完整实跑与最终 Review 状态另在 PR 更新，不可宣称 Issue 完成。 |

R01、R02、R03、R04、R05、R06、R07、R08：全部 **NOT VERIFIED**（两个 primary 均 0 次 qualification；fallback 0 次）。没有可支持的逐例成绩、核心根因判断、Critical Hard Failure 计数、模型间胜负或稳定性结论。

软件验证与模型实跑分开：`.venv/bin/python -m pytest -q` 在先前代码提交上为 271 PASS，后来局部变更的 172 项相关测试为 PASS；最终提交将补跑受影响检查和 `git diff --check`。真实模型只发生上述 8B 预调试，并以资源故障终止；这不是 CI。

当前建议是保持产品模型选择未决，先由负责人处理主机资源故障和下一次实验条件；不基于这个 8B 的资源失败推断其 ADA 推理能力，也不以 Qwen 官方 benchmark 替代本机资格结果。本 PR 为部分交付，等待验收；不合并、不关闭 Issue #10、不启动 C。
