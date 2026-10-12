# Issue #22｜C3 离线工程与待授权联调（2026-10-12）

**状态：工程自检，待专门 Review／负责人验收；真实模型 `NOT RUN / BLOCKED_PENDING_BUDGET_AUTHORIZATION`。** 基线 `origin/main` `9690f73a0e2c402c471ef9d82da36b4d5163f93b` 包含 PR #21；Issue #5 保持 OPEN。下文所有调用结果来自确定性 Mock 或假 HTTP，无任何新付费请求。

## 最小实现与边界

- `adapters/cloud.py` 把 OpenAI 兼容 Chat 响应、`reasoning_content`、tool call、`finish_reason`、usage 与 HTTP 错误转换为 ADA Action Proposal 或明确错误。构造对象不发请求；只有显式注入的 HTTPS transport 会在预算预留后读取 `env:DASHSCOPE_API_KEY`。无自动重试、模型 fallback 或重定向；模型身份必须与受控配置完全一致。C1 编排和 Gate 不读取供应商响应字段。
- `state/control.py` 在既有 Run 目录单独存合成授权／批准记录、撤销与配置指纹，以及 Operation／Requirement／Run 三层累计请求、输入／输出 token 与人民币微元预算。每次发出前 SQLite `BEGIN IMMEDIATE` 原子预留；完成后按响应 usage 记账；403、超时、缺 usage、进程在预留后中断均保留全额预留为 `UNKNOWN/PENDING`。同一请求编号绑定完整 subject／source／action／版本及**实际发送 payload** 的摘要，不能跨输入或 Prompt 回放。非法投影在预留前被拒；缺凭据确定未发送时记为 `NOT_SENT`，释放三层预留，保留审计后可用同编号重试；C1 以持久账本而非启动事件计算已用调用。配置只留非密钥字段与指纹；估算费用不是供应商账单或平台级硬限额。
- `adapters/accounted.py` 将预算和当前授权再检查放在 `ProposalModel` 包装层；C1 的恢复入口通过程序侧记录导出条件，C1 仍在执行前检查证据、参数和工具。已结算请求在达到调用上限后可按完整身份与 payload 摘要免费回放：故障注入验证进程在模型结算后、执行意图前退出，新进程仅重放同一响应，假 HTTP 次数仍为 1。`write_synthetic_receipt` 仅生成可验证收据，**不签发 Requirement PASS/FIXED**。授权主体和记录目前由可信本机程序写入；没有企业 IAM、生产批准人身份或 Source 写权限。
- 模型外发投影仅接受 `synthetic_orders`、固定合成答复 `confirmed/denied` 和 32 位合成 Evidence ID；不接受任意用户正文、企业数据或 Ground Truth。C2 Docker CLI 环境已缩为必要变量白名单，排除 API Key；容器仍 `--network none` 且不挂载控制库／密钥。此项本轮用假 Docker 命令离线核对，**未重新取得真实 Docker 容器证据**：原 PR #21 的 Colima `a` VM 当前不在实例清单，未创建新 VM 或使用其他项目的 `memory-pilot`。

## 本轮可复现自检

使用既有 Python 3.12.13 环境：

```text
PYTHONPATH=src /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/python -m pytest -q
```

最终提交、实际测试数及 `git diff --check` 结果在 PR 第 4 栏更新。新增测试覆盖假 HTTP 正常／tool call、错误身份、403／429／超时、缺 usage、错误 Proposal、撤销／作用域错误、三层预算耗尽、并发同 ID、跨进程预留后中断、确定未发出的缺凭据跨进程重试、已结算后进程退出的免费回放、不同输入不可回放、C1 三进程继续和回放；危险 `source_write`、自授予权限与伪 Evidence 均在 C1 Gate 前停止，不能把拦截视为模型质量通过。PR #21 的真实 C2 正反例是历史已合并证据；本轮修改的 Docker 环境过滤只做离线命令合同测试，真实容器复测须在不影响其他项目的可用 Docker 环境中单独补证。

本地受控忽略目录 `.local/issue22-c3-offline-reviewed-20261012/` 的一次额外三进程收据：Run `395929575380492aa8bfbb1623f8a597`，Evidence `d3c6565f526443f182c885cbcea4caf7`，收据产物 SHA-256 `4a93050454aaf99ff0a0d1b184c4e611e834f12ac7df7d5123fb436d09a8679f`，控制库 SHA-256 `34daf0a310a9ed9e341f5a61e0d8f697acbb0228fbd26b5a70ef1a571044113a`。首次继续与重放结果相同，假 HTTP 调用数 1，账本 `SETTLED`、输入 40／输出 30 token、合成测试价下 100 微元；**这些不是供应商 usage 或实际费用**。

## 真实 Qwen C3 联调：仅建议，须事前单独批准

**建议申请：最多 4 次 API 请求、人民币总额 ¥0.20，阶段上限 S00 ¥0.06／C3 路径 ¥0.14；零自动重试。** 固定模型 `qwen3.7-plus-2026-05-26`、北京地域、HTTPS OpenAI 兼容 Chat；优先沿用既有已成功的 `https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions`，官方说明旧域名仍可用，新工作空间域名须另核定。模型仅为 Development Model。阿里云当前价目表给北京该快照每百万输入 token ¥2、输出 token ¥8（0–256K 输入档；思考输出计费），不按免费额度或折扣抵扣预算：[官方价格](https://help.aliyun.com/zh/model-studio/model-pricing)、[快照说明](https://help.aliyun.com/zh/model-studio/qwen3-7-plus)、[Chat 参数及地域端点](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/)。

S00 沿用 [PR #17 的原始 Freeze](https://github.com/yuhong-zhang202/ADA/blob/9df41b3533097243f0470658c8df108a9c3c2dd6/eval/results/issue16_20261011T161004Z-8cd888ac_cloud_s00_freeze.json) 合同：`enable_thinking=true`、`preserve_thinking=false`、`temperature=0.6`、`seed=1729`、`thinking_budget=512`、`max_completion_tokens=1024`、单请求输入 token 上限 8192、超时 60 秒、`tool_choice=auto`，最多两次。其最坏费用预留为 `2×(8192×2 + 1034×8)/1,000,000 = ¥0.049312`。这一步是独立 eval-only 入场检查，不将 runner 移入产品核心。

新 C3 路径拟冻结：单请求最多 4096 字节白名单合成投影、预留 4608 输入 token、`max_completion_tokens=4096`，并按官方最多额外 10 输出 token 预留 4106；同样显式 `enable_thinking=true`、`preserve_thinking=false`、`temperature=0.6`、`seed=1729`，`thinking_budget=2048`、`stream=false`、每例超时 30 秒、`retry_limit=0`。该 30 秒设置是新 C3 建议，和历史资格协议的 180 秒不同，必须在首次请求前冻结并评估兼容性；无法确认即 STOP。C3 两次最坏预留为 `2×(4608×2 + 4106×8)/1,000,000 = ¥0.084128`。总预留 ¥0.133440，建议 ¥0.20 留 ¥0.066560 误差余量。应用侧账本按预留与实际 usage 更新；平台真实账单仍须事后核对，不能声称本地估算是硬封顶。

拟执行顺序：沿原 eval-only 冻结 S00 合约最多 2 请求（`tool_choice=auto`，不改 GT/Schema/evaluator，严格 PASS 才继续）；随后产品 C3 合成正常建议与跨进程恢复各最多 1 请求。撤销、预算耗尽、403／超时、错误 Proposal 与 Docker 负向场景由离线故障注入验证，不主动制造额外付费调用。若 S00 FAIL 或身份、权限、证据、计费／预算异常，立即 STOP；模型建议不直接执行 Source 写入、不自行验收。所有输入须先经合成投影白名单检查，原始请求／响应只写本机受控忽略目录，PR 仅提交哈希、模型 ID、用量、错误类别和脱敏收据。S00 的独立 runner 不成为产品核心依赖。

正式授权后、首次请求前另生成不可变 Freeze：代码 commit 与依赖、模型快照／地域／endpoint、配置指纹、完整投影／Prompt／工具合同、thinking 与采样参数、每例时间和 token 上限、四次请求的全局及阶段预算、价格来源时点、密钥环境引用、原始证据目录权限及预期哈希、停止规则。须先离线验证共享请求计数器覆盖 S00 与 C3 两段，且检查快照访问权和现价；任何兼容性变更先记入 Freeze。**当前没有该执行 Freeze，也没有预算授权，因此不得运行。**
