# RAG 双组真实试验：执行记录

2026-10-24 负责人在累计¥22及完整方案交付后确认“继续推进，我需要明确结果”。[授权转录](https://github.com/yuhong-zhang202/ADA/issues/32#issuecomment-6376891417)绑定两组3+6请求、既定合成资料/通用方法外发范围；不扩展Gate A原验收，不合并PR或关闭Issue。

基于PR #34的0b011c6152b8e639312ed9c1d25f29a63363e58b，独立分支issue32-rag-pilot-live-20261024。新增脚本只运行原需求分析/起草/复核前缀；工具路径由LLM决定。生产Workflow不变。总账通过显式v24修订保留全部历史，旧窗口失效，新增2run/最多9请求；control3、enhanced6，当前单次预留¥0.811368，最坏¥7.302312。新UNKNOWN停止后续两组请求，已知错误停止本组，不重试。旧2笔UNKNOWN保持原值。

官方[北京价格](https://help.aliyun.com/zh/model-studio/model-pricing)本日核实qwen3.8-max-0902输入¥12/百万token、输出¥36/百万token，含思考；不预估缓存/赠金折扣。输入43008、输出8192+10预留、thinking2048、180秒、零重试、temperature0.6、seed1729。

独立评分在任何输出前冻结：eval/rag_pilot_s1_v1/scoring.json，SHA256 `1f336e24a34d60a6e54e45d56be41839b7636aa43fd3f539afb750d0bbf37d4f`。由正常S1及规则推导12个覆盖单元（10关键），不是历史诊断答案；runtime只记录摘要，不读取评分文件。后续独立评审先看匿名需求及正常资料，再看轨迹核实引用和机制使用；不由结构检查器签语义PASS。

运行前作者测试：75项通过，包括原v23预算/窗口回归及新v24完整预留、历史保留、3/6硬上限、重复arm拒绝、新UNKNOWN停止、错误不重试、假transport接原真实图和计费链、撤权已知未发送。初次接线测试两组均发现JSON元组/列表导致resume_version_changed，已在manifest序列化边界修复后复测通过；此故障发生在测试副本，没有付费请求。

当前状态：运行器实现与自检完成，专门代码审查及真实运行待完成。本文件不预写质量结论。Gate A进度75%。

复现依次使用 `scripts/run_rag_pilot.py prepare`（生成获准的小语料/冻结记录）、`amend`（显式原账本修订）、`execute --arm control`、`execute --arm enhanced`。所有命令需要明确的原阶段目录、原只读环境和新的实验工作目录；不使用新的业务账本。execute须在同一个关闭命令跟踪的shell中source已批准凭据文件，仅输出PRESENT/MISSING；无额外连通性测试。密钥不进Docker、上下文、代码或报告。
