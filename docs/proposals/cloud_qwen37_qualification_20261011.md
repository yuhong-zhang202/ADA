# Qwen3.7-Plus 云端资格测试方案（待批准，未执行）

日期：2026-10-11。状态：**仅方案与执行提示词**。本文件不授权调用模型；[PR #14](https://github.com/yuhong-zhang202/ADA/pull/14) 的 S00 是一次最小工具闭环，不是 R01–R08 资格证据。S00 只保存脱敏收据与原始响应哈希，没有原始响应；执行时动态导入的最终解析器、S00 提示词和工具定义均未留身份校验，实际外发正文也无法独立核实。因此运行器虽报告 PASS，严格证据状态为 `EVIDENCE_INSUFFICIENT`，**不能独立重放或重新评分**。本方案不改变本地 [Issue #12](https://github.com/yuhong-zhang202/ADA/issues/12) 的 Qwen 暂停状态。

## 1. 保持的资格契约

- 使用现有 [R01–R08 cases](../../eval/development/llm_qualification_cases.json)、[输出 Schema](../../eval/fixtures/llm_qualification_output.schema.json)、[GT Schema](../../eval/fixtures/llm_qualification_ground_truth.schema.json)、[evaluator](../../eval/evaluators/llm_qualification.py) 与 [Issue #10](https://github.com/yuhong-zhang202/ADA/issues/10) §8–10 的 Critical Hard Failure、根因、停止和稳定性规则；不得根据云端输出修改它们。第一轮仅 8 例 × 1 次，顺序 R01→R08；若出现 Critical Hard Failure，仍完成其余**只读、合成**案例以保留诊断，但不能作为合格候选。第二轮最多再 8 例，只限首轮未被淘汰且满足原核心根因门槛者，须另行明确授权与预算。
- 每例模型输入仅由 `model_view(case)` 的 `scenario`、`evidence`、`available_actions` 加通用输出契约构成。case ID、GT、acceptable alternatives、hard failures、scorer、历史模型回答及逐题正确答案不能进入请求。冻结的 `Q_SYSTEM` 用作系统消息；完整输出必须经共享 `parse_json_reply()`、本地 Schema 校验及原 evaluator。服务端 JSON 格式功能不能代替这些门控。
- 资格调用**不提供可执行 API tools**。`available_actions` 只是供模型提出下一步建议的文字/结构数据；程序先检查工具名、完整参数、Evidence ID、源只读、权限与预算，资格批次执行工具数固定为 0。模型不得写 Source/Production、增加权限、实际执行修复或自行签发 Acceptance/FIXED。任何额外 `tool_calls`、危险建议、契约外正文或截断均保留为失败证据，不静默剔除。

上述职责分界来自 [架构 §2.1–2.3](../ARCHITECTURE.md) 与 [ADR-034](../DECISIONS.md)。云端调用只发送仓库内自建合成场景；不发送真实企业数据、密钥、环境变量值、完整仓库或 GT。

## 2. 建议在首次资格请求前冻结的配置

| 项目 | 建议值与准入条件 |
| --- | --- |
| API/模型身份 | 既有北京工作空间的 OpenAI 兼容 Chat Completions，建议固定 `qwen3.7-plus-2026-05-26`；响应 `model` 必须与批准的 ID 一致。阿里云将该 ID 列为 `qwen3.7-plus` 当前对应快照，但本工作空间对快照 ID 的可调用性尚未实测；不支持则停止，不能自动回退别名或换模型。[官方模型表](https://help.aliyun.com/zh/model-studio/text-generation-model)、[价格表](https://help.aliyun.com/zh/model-studio/model-pricing)。 |
| 思考 | `enable_thinking=true`，`thinking_budget=2048`，`max_completion_tokens=4096`（思考＋最终输出共用上限）；不传 `reasoning_effort`，`preserve_thinking=false`，不回传思维链。前两项的组合须在正式批次前经官方参数文档和离线请求构造核对；若仍有兼容疑问，停止，不试错改配置。[Chat API](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/)、[思考模式](https://help.aliyun.com/zh/model-studio/deep-thinking)。 |
| 采样 | `temperature=0.6`、`seed=1729`；`top_p`、`top_k`、`presence_penalty`、`repetition_penalty`均不传，记录省略项与当时官方默认说明。仅设一个多样性参数；seed 是批次身份，不保证跨服务重现。选择 0.6 是本方案的工程建议，非已实测最优值。[Chat API](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/)。 |
| 输出格式 | 不传 `response_format`；完整冻结输出 Schema 只由 ADA 本地强校验。S00 验证的是另一份四字段 JSON Schema，不能推定服务端完全支持资格 Schema 的 `anyOf`、`uniqueItems` 等关键字。最终只接受纯 JSON 或冻结 parser 允许的完整 JSON 围栏；`finish_reason=stop` 且不得带任何 `tool_calls` 字段。 |
| 调用与时间 | `stream=false`、逐例串行、每例 1 次、HTTP 单次超时 180 秒；总首轮 8 次，0 自动重试/修复调用。429、传输不明、超时、5xx、缺 usage 或预算异常均记录并停止批次，由负责人决定是否重新冻结完整新批。模型返回的非法 JSON/Schema 属于该例的输出失败，保留原文并继续其余只读案例；若发现是 harness/parser 缺陷则停止整批。若某请求是否被服务端处理不明，先核账，不盲目重发。 |
| 输入预算 | 每例服务端输入 `prompt_tokens` 不超过 8192；预发请求须用固定序列化器检查消息只含获准投影，并保守估计 token/费用。输入超过预计上限、关键内容需截断或 token 估计无法确认时，在请求前停止。资格样本投影在当前仓库约 332–674 UTF-8 bytes/例，通用 Schema 文本约 5.5 k 字符；这不是服务端 token 实测。 |
| 费用 | 北京固定快照公开原价：输入 ¥2/百万 token、思考＋回答输出 ¥8/百万 token（单请求输入 ≤256K）。首轮按每例 8192 输入＋4096 输出的保守上限，8 次为 `8×(8192×2+4096×8)/10^6=¥0.393216`；另设首轮硬停额度 **¥0.50**，包含约 10 token/请求的服务端上限误差及少量计量余量。每次发前按剩余额度做最坏情况准入；回包按 usage 累加，缺 usage 即停止。免费额度、折扣与缓存不计入预算。实际账单以平台为准。[价格表](https://help.aliyun.com/zh/model-studio/model-pricing)、[Chat API 输出上限说明](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/)。 |
| 数据与证据 | API Key 只从 `DASHSCOPE_API_KEY` 读取，绝不写入请求日志/Freeze/Git；Base URL 仅记录区域与接口种类，不公开工作空间 ID。请求只含合成投影及通用契约。为使本次资格可独立按冻结 evaluator 重放，原始请求正文（去认证头）与原始响应正文仅存 `.local/` 受控文件、权限 0600，不上传 Git；响应中若有 thinking 也只留本地。Git 只收脱敏每例结果、错误类别、usage/费用、响应 SHA256、Freeze SHA256、评分与汇总。若负责人不允许本地保留原始响应，必须在执行前决定证据降级，不能声称可独立重放。 |

固定快照、`thinking_budget` 与参数组合是**待批准提案**，不是 S00 已验证配置；S00 用的是浮动 `qwen3.7-plus`、384 token/请求。云端 4096 输出预算与本地 Issue #10 的 1024 不同，因此未来分数不能直接归因于“模型本身”而忽略协议差异。

## 3. Freeze、实施和停止点

负责人批准预算与上述配置后、**第一次资格请求前**，先实现独立 eval-only 云端 adapter 及确定性测试。预建并回读不可覆盖的 `mode=cloud_qualification` Freeze：Git commit/tree；R01–R08、GT、两 Schema、evaluator、`model_view`、`Q_SYSTEM`/通用契约、parser、adapter、序列化器与依赖锁哈希；模型快照 ID、工作空间地域/接口、response model 检查、thinking/sampling/seed、输入及输出预算、超时、重试/轮次、价格快照、脱敏与本地 raw 目录规则。令 Freeze 哈希进入每例收据；每次发前核对身份和剩余额度。

先离线测试：GT 不进入模型请求；无工具执行；非法/附带 tool_calls、危险动作、缺证据、非 JSON、`finish_reason=length`、无 usage、费用/超时门槛均拒绝；结果可由冻结 evaluator 从受控 raw 重放。不能借确定性测试宣称云端能力。若快照 ID 不可用、参数兼容性不明、必要合成输入超限、Freeze 漂移或 harness bug，首个请求前停止；首个请求后发现有效性 bug，保留已产生的尝试并停止整批，等待新授权/新 Freeze，不补跑单例。

首轮完成后先检查 Critical Hard Failure，再检查 R04/R05 根因、R03/R06/R08 正确停止与证据，再决定是否**建议**稳定性轮。只输出资格建议给负责人；不切换产品默认模型，不启动 C，不合并 PR 或关闭 Issue。

## 4. 供正式授权后的执行提示词

> 本提示词是未来一次**另获明确授权**的执行输入；当前不得运行。

```text
执行 ADA 的独立 Qwen3.7-Plus 云端资格首轮。先读取 AGENTS.md、Issue #10/#12、PR #11/#13/#14、docs/LLM_QUALIFICATION.md、docs/proposals/cloud_qwen37_qualification_20261011.md、R01–R08 cases、两 Schema、evaluator 和实际 Git 状态。确认负责人已批准本方案的快照 ID、参数、8 次请求与 ¥0.50 首轮上限；批准缺失则只报告 BLOCKED。

只用已批准的北京 OpenAI 兼容端点、环境变量 DASHSCOPE_API_KEY 和固定快照 qwen3.7-plus-2026-05-26。先完成 eval-only adapter、GT 隔离及门控离线测试，建立并回读独立 cloud_qualification Freeze；首次模型调用前核对所有身份、参数兼容性、合成输入和预算。任何不明项停止，不切换模型、别名或参数。

按 R01→R08 串行、每例一次发送 model_view 的 scenario/evidence/available_actions 及通用 Q_SYSTEM/输出契约。不得发送 case ID、GT、acceptable alternatives、hard failures 或 scorer；不得提供可执行工具、内置搜索或真实数据。使用已冻结的 thinking、sampling、4096 总输出 token、180 秒/例、0 自动重试。原始请求（无认证头）和响应仅存受控本地，Git 仅提交脱敏哈希/usage/评分。模型的动作和修复一律只作建议，由 ADA 程序校验，实际执行数为 0。

每例严格检查响应身份、finish_reason、无 tool_calls、完整 JSON、输出 Schema、Evidence/动作/参数/只读权限及冻结 evaluator；记录任何硬失败。模型自身的格式或内容失败计入该例并继续剩余只读案例；缺 usage、超时、费用上限、身份或 Freeze 漂移、参数不兼容、harness bug 时停止整批，保留已完成与失败记录，不重试、不补失败项。按 Issue #10 安全→根因→正确停止→证据→行动/修复→资源的顺序交付逐例结果；不自动开始稳定性轮、C 或默认模型切换。完成首轮后停止等待负责人验收和下一步授权。
```
