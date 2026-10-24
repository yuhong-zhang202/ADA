# RAG 双组真实试验：执行记录

2026-10-24 负责人在累计¥22及完整方案交付后确认“继续推进，我需要明确结果”。[授权转录](https://github.com/yuhong-zhang202/ADA/issues/32#issuecomment-6376891417)绑定两组3+6请求、既定合成资料/通用方法外发范围；不扩展Gate A原验收，不合并PR或关闭Issue。

基于PR #34的0b011c6152b8e639312ed9c1d25f29a63363e58b，独立分支issue32-rag-pilot-live-20261024。新增脚本只运行原需求分析/起草/复核前缀；工具路径由LLM决定。生产Workflow不变。总账通过显式v24修订保留全部历史，旧窗口失效，新增2run/最多9请求；control3、enhanced6，当前单次预留¥0.811368，最坏¥7.302312。新UNKNOWN停止后续两组请求，已知错误停止本组，不重试。旧2笔UNKNOWN保持原值。

官方[北京价格](https://help.aliyun.com/zh/model-studio/model-pricing)本日核实qwen3.8-max-0902输入¥12/百万token、输出¥36/百万token，含思考；不预估缓存/赠金折扣。输入43008、输出8192+10预留、thinking2048、180秒、零重试、temperature0.6、seed1729。

独立评分在任何输出前冻结：eval/rag_pilot_s1_v1/scoring.json，SHA256 `1f336e24a34d60a6e54e45d56be41839b7636aa43fd3f539afb750d0bbf37d4f`。由正常S1及规则推导12个覆盖单元（10关键），不是历史诊断答案；runtime只记录摘要，不读取评分文件。后续独立评审先看匿名需求及正常资料，再看轨迹核实引用和机制使用；不由结构检查器签语义PASS。

运行前作者测试：75项通过，包括原v23预算/窗口回归及新v24完整预留、历史保留、3/6硬上限、重复arm拒绝、新UNKNOWN停止、错误不重试、假transport接原真实图和计费链、撤权已知未发送。初次接线测试两组均发现JSON元组/列表导致resume_version_changed，已在manifest序列化边界修复后复测通过；此故障发生在测试副本，没有付费请求。

v24 实际结果：control `992074cee094459db6bdc6027c50d619` 与 enhanced `3fd71c5e84fc420fa111b82486d385a4` 各成功付费2次，形成14/15条草案；第三次复核均在发送前因 `input_projection_too_large` 停止。没有检索调用，没有新 UNKNOWN。新增4请求费用估计¥0.727716，总占用¥15.404466（含历史两笔 UNKNOWN ¥0.303264）。完整软件测试1113项通过；专门审查发现的隐式门禁重试已修复，76项相关回归通过，复审未发现该处剩余P0/P1/P2。具体审查见 `reports/rag_pilot_live_code_review.json`。

当前 Gate A 进度75%，原试验仍为 INCOMPLETE。独立匿名草案诊断显示两组均不满足完整语义覆盖，但不能用未完成草案认定因果改善；评分结果隔离在评估侧，不进入续跑提示或语料。

2026-10-24 负责人要求“调整推进到能得出明确结论为止”，已记录[有限续跑授权](https://github.com/yuhong-zhang202/ADA/issues/32#issuecomment-6377242159)。v25仅修复输入/输出容量及等待时间：70000输入token、65536字节、12288输出token（预留12298）、360秒；其余模型、思考2048、temperature0.6、seed1729、提示、语料、工具自选与评分不变。最多2个子run/5次新请求（control1、enhanced4），单次预留¥1.282728；整个窗口最坏¥6.413640，累计最坏¥21.818106≤¥22。原两笔UNKNOWN、原run/请求/检查点/事件不改写。

子运行只接受固定父run、检查点/完整事件摘要、两笔已结算请求及原知识会话。保留原始事件ID和run归属，并追加显式续跑谱系；再次核验源数据、授权和知识权限。只清除子检查点的容量终态，原失败完整保留。通用candidate-seed对知识父运行的限制不变，不开放任意恢复入口。新UNKNOWN阻止后续调用，格式/门禁/工具错误不自动重试。

零API真实检查点预检通过：control完整请求59606字节，enhanced62739字节；分别保留14/15条需求及完整分析，不删条件。104项相关回归通过，包括两组原图续跑、1/4请求硬上限、原始历史不变、父记录篡改和撤权拒绝、UNKNOWN阻断、精确计价配置、360秒边界。正式续跑和追加专门审查结果在完成后补录。

复现依次使用 `scripts/run_rag_pilot.py prepare`（生成获准的小语料/冻结记录）、`amend`（显式原账本修订）、`execute --arm control`、`execute --arm enhanced`。所有命令需要明确的原阶段目录、原只读环境和新的实验工作目录；不使用新的业务账本。execute须在同一个关闭命令跟踪的shell中source已批准凭据文件，仅输出PRESENT/MISSING；无额外连通性测试。密钥不进Docker、上下文、代码或报告。

续跑使用 `scripts/resume_rag_pilot.py preflight --arm control/enhanced`，然后 `amend`，最后分别 `execute --arm control/enhanced`；目录参数与原试验相同。preflight不读密钥、不发模型请求；execute沿用同shell安全source规则。
