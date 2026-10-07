# Issue #10 本机模型资格执行记录

执行前记录：2026-10-08，分支 `issue-10-resource-smoke-qualification`，起始远端 main `9cb1ab3274b4b554c2a4072373a545e711906664`。以下是**首个真实模型调用前**固定的配置；本段不代表已经运行或通过。

## 固定方法和预算

- 原生现有 `llama-server` 0.5.0-dev commit `631109b34`，`127.0.0.1:18080`，GGUF 内嵌 Jinja，reasoning on，reasoning-format deepseek；`context=4096`，parallel=1，GPU layers=auto（运行器 fit 默认 on、目标留 1024 MiB；不自行降低 context），禁 context shift，单请求。没有云端后备。
- 8B / 3B Ministral：官方推荐 temperature 0.7、top_p 0.95；官方未指定 top_k / min_p / presence penalty，固定为 40 / 0 / 0。Qwen3.5-9B：官方 thinking general task 推荐 temperature 1.0、top_p 0.95、top_k 20、min_p 0、presence penalty 1.5、repeat penalty 1.0。全部固定 seed 1729、repeat penalty 1.0。
- S00 分别用工具和最终输出最多 384 token/请求；一次 cold 和最多两次 warm，完整尝试 300 秒、总计 900 秒。资格单次模型调用最多 1024 生成 token、300 秒、首轮 seed 1729，合规稳定性轮同 seed 1729。每轮 8 例，每候选最多 16 次；无自动第三轮。parser/transport 最多一次重试，保留先前失败；当前执行器对 cold 失败不自动重试，warm1 失败时最多尝试 warm2。资格失败项不自动重试。
- 模型提出的资格动作只作建议，不实际执行；正式输入由 `model_view` 投影构造，case id、GT、alternatives、hard failures 和 scorer 不进入模型消息。S00 仅用单独 synthetic source。
- 原始请求/响应和 server log 只在被 `.gitignore` 排除的 `.local/issue10/`。此报告和 Git 仅留脱敏摘要、身份哈希与原始文件哈希。离散资源采样不代表峰值；非流式 API 不提供可核实首 token 时间，将标为缺失。

固定来源：Issue #10 §3–9；[Ministral 官方固定版本卡](https://huggingface.co/mistralai/Ministral-3-8B-Reasoning-2512/blob/81eaece1948f3875421d9a45bc55487d10e2d894/README.md)、[Qwen 官方固定版本卡](https://huggingface.co/Qwen/Qwen3.5-9B/blob/c202236235762e1c871ad0ccb60c8ee5ba337b9a/README.md)。Qwen 使用社区量化仅作固定运行资产，能力依据仍是官方卡。Mistral 的 3B 仅在 Issue 触发条件满足时启动。

## 实际结果

待真实下载核对、兼容调试、正式 Smoke 和资格运行后填写。尚未开始 C。
