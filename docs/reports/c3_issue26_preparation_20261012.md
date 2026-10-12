# Issue #26｜C3 单次新合同准备（不收费）

**结论：** 本轮只准备新批，真实模型 Proposal **NOT RUN**，程序 Gate 的合法／非法路径只做 Mock／假 HTTP 验证，Requirement 业务 Acceptance **NOT PERFORMED**。Issue #24 的三次请求和失败结论不变。新批付费状态 `PAID_CALL_BLOCKED_PENDING_AUTHORIZATION`。

## 基线与修订

- 起点为 `origin/main` `a54bc97bf94c016685bdadaaee879ed309241ed5`，独立分支 `issue26-c3-contract-20261012`。历史 [Issue #24 报告](c3_live_issue24_20261012.md)、Freeze、raw、脱敏收据未改；无 Key 的原始证据只读 replay 再次核实三次已结算、S00 PASS、C3 `action_denied`、程序费用估算 ¥0.014916，平台账单仍未核。
- 只改未来 `OpenAICompatibleProposalModel.project()` 的 system 输入合同：顶层恰有 `tool, parameters, reason, evidence_ids`；`write_synthetic_receipt.parameters` 只含投影指定的 `answer`；`source` 仅是上下文，`evidence_id` 在顶层 `evidence_ids` 数组。Adapter 不删字段，原 `RecoveryController.gate()` 的精确参数、证据和执行权限检查不变。
- 新 eval-only 脚本 [issue26_c3.py](../../eval/issue26_c3.py) 用独立 Run/Requirement/请求编号、三层各一次预算、零重试与合成投影。准备阶段不读取 Key；代码提交后 `prepare` 产生新批 0400 Freeze、0700/0600 本地目录并回读。Freeze 锁定代码、依赖、Prompt/完整请求字节哈希、端点、模型、价格假设、预算和停止／重放规则。新批准后才可 `execute`；`replay` 以 SQLite 只读方式核对 raw、持久响应哈希、授权／配置／预算／审计账本、Gate 在执行意图前的顺序与合成产物。脚本不引入 S00 或 GT。

## 单次费用与授权门槛

固定模型 `qwen3.7-plus-2026-05-26`、北京 HTTPS OpenAI-compatible Chat；thinking 开、preserve 关、thinking budget 2048、temperature 0.6、seed 1729、非流式、30 秒、零重试。输入最多 4608 token、`max_completion_tokens=4096` 另预留 10 token。按 2026-10-12 查看[阿里云北京地域固定快照公开原价](https://help.aliyun.com/zh/model-studio/model-pricing)输入 ¥2／百万、输出含思考 ¥8／百万，预留 `(4608×2+4106×8)/1,000,000 = ¥0.042064`，低于待批准上限 ¥0.05。价格、模型可用性须在真正首次调用前复核；这是程序估算，不是平台账单硬封顶。

负责人必须先明确批准本轮人民币预算和调用次数，并在 GitHub Issue #26 留下独立授权评论；脚本核对账号 `yuhong-zhang202` 及评论中的**具体批次与 Freeze 哈希**。GitHub 账号字段本身不能替代本次负责人的明确批准。评论的一整行必须采用由该批 `prepare` 输出的精确文字，形式为：

```text
ADA-ISSUE26-C3-AUTHORIZE batch=<NEW_BATCH> freeze_sha256=<NEW_FREEZE_SHA256> model=qwen3.7-plus-2026-05-26 max_requests=1 max_cny=0.05
```

脚本在付费前经 GitHub API 核对评论 ID、作者、Issue、批次、Freeze 和精确上限；**编辑过的评论也拒绝**，因此不能把已用评论改成另一批授权。失败即 STOP。当前评论不存在，不能使用旧 Issue #24 余额。执行前还必须回读新 Freeze、工作树 clean、代码身份不漂移，且 Freeze 的价格快照不超过 24 小时；过期须重新核价、准备**新**批并取得对应新批授权。预算和请求槽由三层持久化账本限制，超时／扣费不明不重试。

拟执行命令（仅在上述批准及前置检查完成后）：

```bash
PYTHONPATH=src python -m eval.issue26_c3 prepare
PYTHONPATH=src python -m eval.issue26_c3 execute <NEW_BATCH> --authorization-comment-id <OWNER_COMMENT_ID>
env -u DASHSCOPE_API_KEY PYTHONPATH=src python -m eval.issue26_c3 replay <NEW_BATCH>
env -u DASHSCOPE_API_KEY PYTHONPATH=src python -m eval.issue26_c3 execute <NEW_BATCH> --authorization-comment-id <OWNER_COMMENT_ID>
PYTHONPATH=src python -m eval.issue26_c3 revoke <NEW_BATCH>
env -u DASHSCOPE_API_KEY PYTHONPATH=src python -m eval.issue26_c3 execute <NEW_BATCH> --authorization-comment-id <OWNER_COMMENT_ID>
```

重复 `execute` 只重用同一已结算 Proposal，不发第二次；合成批准撤销后应 STOP。raw 仅留 `.local/issue26_c3/<NEW_BATCH>/`，不含认证头或 Key，不上传 GitHub；对外只发哈希、用量、估算费用和分项结果。若真实模型再次输出非法 Proposal，保留失败，不调 Prompt 追分。即使产物得到外部哈希验证，也仍无 Requirement 业务 Acceptance。

## 离线与 Docker 状态

适用回归涵盖合法 Proposal 生成受控合成收据、额外参数／错误证据／越权动作被原 Gate 拒绝、权限撤销、三层预算、跨进程同 ID 免费回放、原始响应哈希、完整起始历史、授权／配置／预算／审计账本、Gate→意图→完成→验证顺序、产物哈希与缺损拒绝。测试使用 Mock 或假 HTTP，不代替真实模型联调。`PYTHONPATH=src <项目 Python 3.12 venv>/bin/python -m pytest -q` 在当前代码为 **417 passed**；后续若有实质修改，按 PR 最终提交复测。`git diff --check` 与按当前环境 Key 字节及常见凭据形态扫描本次暂存文件均通过。

PR #27 首次 Codex Review 对初始提交指出三项实质问题：授权评论可跨批重复使用、只读重放未约束 Gate 与执行产物的事件顺序、原始响应哈希未持久固定。均在本任务范围内离线修复并加定向测试；最终提交须重新 Review，首次 Review 不能代替最终审查。

第二轮 Review 又指出一条评论可包含多个批次授权行，以及前置需求／证据／Manifest 缺失时 replay 可能误报产物已验证。现要求评论中恰有一条精确批次指令；replay 只读校验整段起始事件的 Run/Requirement 身份、顺序、配置、证据文件和 Manifest，再检查后续执行链。缺损故障注入已覆盖，最终提交仍待复审。

第三轮 Review 指出评论编辑可转移批次，以及重放未覆盖账本中全部请求身份字段。现拒绝 `updated_at != created_at` 的评论，并核对 subject、source、action、input/requirement version；相应负例已补，仍待最终复审。

第四轮 Review 指出表结构仍不足以证明原授权、配置、三层预算和审计行未损坏。现对既有控制库做只读逐行核验，允许有配套审计的合成撤销；付费前同样先运行只读 replay。配置／预算／授权／审计删除或篡改均在发送前 STOP，已结算产物的 replay 也拒绝。最终提交仍待复审。

第五轮 Review 指出：受损账本可把已结算请求伪装成 `NOT_SENT` 并尝试再次发送；授权审计也可能被改成请求预留早于授予。现对 `PENDING`／`UNKNOWN`／`NOT_SENT` 分别核对请求身份、状态、审计及证据；只要曾有请求行且未结算，`execute` 一律 STOP、不自动重发。四份授权审计必须先于预留，撤销必须晚于预留。已用假响应和 SQLite 故障注入覆盖，仍待最终复审。

第六轮 Review 指出：若请求行和审计／raw 都损坏或丢失，Run 中残留的模型调用事件仍可能被误判为未开始。现仅允许原冻结的七条初始事件且无恢复锁或尝试目录时返回 `NOT_STARTED`；任何额外 Run 事件或恢复痕迹均在授权检查前 STOP。删除请求行后保留调用事件／锁的故障注入已覆盖，仍待复审。

第七轮 Review 指出悬空恢复符号链接不被 `Path.exists()` 检出，以及响应哈希表中非本请求 ID 可能被忽略。现明确拒绝恢复锁、尝试目录和原始请求／响应位置的悬空符号链接及任意既有路径，且只读检查整张响应哈希表最多一个精确请求 ID；悬空链接和错误 ID 的故障注入已覆盖。

第八轮 Review 指出 `runs` 祖先目录可被替换为符号链接，以及已结算请求的撤销审计可被排序在结算之前。现只读 replay 在授权前逐层拒绝 `runs` 与具体 Run 目录链接；对 `SETTLED` 要求所有撤销审计严格晚于请求结算。两种链接替换与结算／撤销顺序篡改均已离线注入验证。

第九轮 Review 指出产物文件虽是普通文件，父级 `attempts` 或具体尝试目录仍可能指向外部。现只读 replay 在认定产物验证成功前检查两层父目录均为非链接真实目录；两层链接替换负例均在假 HTTP 合法产物测试中拒绝。同时检查 SQLite sidecar 悬空链接，避免只靠 `exists()` 判断其不存在。

第十轮 Review 指出成功产物可缺少模型调用、用量、人工答复事件，或 Gate 原因被篡改而仍误报验证通过。现 `synthetic_artifact_verified=true` 前逐项核对冻结初始事件后的模型调用／用量、精确 Gate、人工答复、执行意图、完成、外部验证与可选恢复状态；允许同一已结算请求的受控 replay 前缀，拒绝缺行和参数漂移。失败 Proposal 仍保留原失败，不靠补写事件制造成功。

最终提交的完整复审指出：进程若在已结算调用的用量、Gate 或人工答复事件之后、执行意图之前中断，合法免费恢复会留下一个未完成前缀；先前的成功链校验会把它误判为受损。现按确定性状态序列允许这些中断前缀，并要求最后一段仍具备完整成功链。三处持久化后故障注入证明再次恢复只复用原请求，假 HTTP 总调用数仍为 1。低风险意见如有则单独记录，不因此反复改合同或增加模型实验。

本机只读检查：`docker context ls` 只有默认 `/var/run/docker.sock` 与 `colima-memory-pilot`；`colima list` 仅显示已停止的 `memory-pilot` profile，默认 daemon 不可连接。没有 ADA 自有可安全复用的 daemon/image；未启动其他项目 profile、创建 VM 或下载镜像。新增 Key 白名单的**真实容器增量补证 BLOCKED**；现有纯宿主侧假 subprocess 测试不能算 Docker 实测。Docker 阻断与未来一次宿主侧 C3 请求分开。

## 状态边界

C1/C2/C4 已在 PR #21 合并并经历史验收；本轮没有重新验收它们。C3 宿主侧离线 Gate、合成授权、预算和恢复可做工程准备；新合同的**真实模型合法性、真实 Gate 通过、产物验证均未发生**。产品 Gate A 仍需独立实现数据需求到调查、证据、沙盒修复、Acceptance 与报告的业务闭环；生产模型资格仍未通过。本 PR 不自动推进 Gate A、合并或关闭 Issue。
