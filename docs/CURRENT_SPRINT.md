# 当前阶段：Gate A / Issue #30

2026-10-24：负责人已确认恢复建议。实现需求级独立受阻审查、澄清与批准分离、局部修复及保留未验收项；真实 Docker＋容器外检查的软件集成通过，模型/负责人/语义审查均为测试替身，不计为 Gate A 实证。已核实 run24 候选可合法复用，run28 仍拒绝嵌套导入。稳定代码d2f338f完整回归1162项通过，专项审查1 P1/3 P2均已修复并完成限定复审；真实Docker和预检通过。唯一 v26 窗口（最多1run/16总请求）可进入批准范围内的实际启动检查；原账本尚未迁移、未发新请求。Gate A进度75%，完整语义与同版真实闭环仍未完成。见 [恢复执行记录](GATE_A_RECOVERY_EXECUTION.md)。

### 上一阶段：S1局部知识检索对照

Issue #32 真实对照已完成需求前缀：容量修复后两组均完成分析、草案与复核，分别14/15条需求；但增强组检索/读取/结构检查调用为0，不能认定RAG起效。独立最终需求盲审已完成：两组均NOT_MET，control关键未完整覆盖7/10、enhanced5/10。增强组文本分数较高，但未实际检索，不能归因于RAG。Gate A仍75%，没有新的数据产物验收。整个pilot6次业务API估计¥1.706868；原总账累计占用¥16.383618/¥22（含两笔历史UNKNOWN预留¥0.303264），剩余¥5.616382，无新增UNKNOWN/PENDING。修复通过1119项完整回归、专门审查后105项相关复测及限定复审。见 [PR #35](https://github.com/yuhong-zhang202/ADA/pull/35)、[实际收据](reports/rag_pilot_v25_results.json) 和 [执行记录](RAG_PILOT_EXECUTION.md)。

### 当前：目标进度75%，关键卡点为完整需求质量与同版验收闭环

此前82%缺少可复算分项，已由[进度证据表](reports/gate_a_progress_audit.json)更正：10项等权，证据齐备10分、部分5分、未达0分；6项有证据、3项部分完成、1项未达，合计75%。这是作者的交付进度估计，不是正式验收、剩余工期或成功概率。历史工程结果只支持原版本。

run24独立需求审查已完成，34项需求虽覆盖全部8条款，仍有9项P2，完整语义NOT_MET。程序如实报告未完成；本轮未批准、未生成产物、未验收。8次候选自评没有证明语义质量通过。详见[实际需求审查](reports/gate_a_local_review_run24.json)。

本次零API修复：为被拒候选与当前需求的重复字段提供可精确展开的引用，保持原上下文/合同/输入硬限；实际失败点投影从超限变为保守输入60963≤61440。完整需求、规则、追踪与统计保留，沿用原策略明确省略两条旧行样本；原失败终态不改。独立外部审计器核对源/需求/产物/验收版本与事件先后，run24证据包明确缺少本轮产物、历史前后验收及独立语义覆盖，不补签PASS。两项开发审查发现的事件先后缺陷已修复并加负例；386项相关回归通过（15.69秒）；1ffcb54专门Review完成，另发现对齐链/JSON类型比较两项P2，已修复，49项受影响回归通过（6.25秒）；4165a39限定专门复审已完成，无新增可操作P1/P2。

原总账仍24run/269请求，267 SETTLED估算¥8.111806＋2 UNKNOWN全额预留¥0.303264=¥8.415070，剩余¥1.584930，无PENDING。本次新增付费调用0；没有新窗口或账本重置。受影响测试与专门复审均已完成；下一步实施已记录的候选续做设计，并准备有明确质量假设的有限验证；不再从头重复17次分析/草案/自评。需求质量、完整条件覆盖和最新同版真实闭环仍未完成，无需负责人处理凭据或云环境问题。


### 历史快照：run24完成草案、自评和六源调查；修订失败后输入超限停止

目标进度暂记82%（旧里程碑估计，当前分项不可复算，不是验收通过率）。run24（ed3b120fae64436c9b6ad75fe3672653，manifest801faf7）完成全部8条款34项需求、46项分析、8次候选复核和6个源检查。第25次refine_requirements因analysis_resolution_requirement拒绝；下一纠正请求投影超限，在预留/发送前停止。终态INCOMPLETE_MODEL_input_projection_too_large，没有本轮负责人批准、沙盒或验收。候选修订并非正式需求，不以旧run产物补签。

原总账24run/269请求，267 SETTLED估算¥8.111806＋2 UNKNOWN全额预留¥0.303264=¥8.415070/¥10，余¥1.584930，无PENDING。本轮25请求均结算。v20轮次已用尽，不立即开启从头重跑。先保存原失败、零API回放引用/上下文缺陷，并对实际最终需求做独立语义审查；再决定最小必要修复和有限验证。完整目标尚未达成。

两项并行只读诊断确认：完整需求语义与同版实际验收证据仍未闭合，候选自查不是独立验收。基线允许证据支持的BLOCKED/DEFERRED正确终态，不要求全部需求PASS；但工具失败/未知覆盖不能冒充业务受阻。外部证据审计器正在开发，目的是重验真实产物与列出未覆盖条件，不能凭AI PASS标签给整条需求放行。详见gate_a_run24.json及gate_a_bottleneck_audit.json。


### 历史快照：run23完整分析覆盖失败；v20通用覆盖修复已审查

目标进度82%。run23（b322666c790741b384c5e7696fe9c9fe，manifest55d7a0b）两次只分析S1/S2，宿主拒绝后模型误修为增加同两条的细节，仍遗漏S3–S8；终态TOOL_CONTRACT_OR_SYSTEM，无正式需求/调查/沙盒/验收。两次均SETTLED；原总账23run/244请求，242 SETTLED估算¥7.124764＋2 UNKNOWN预留¥0.303264=¥7.428028，余¥2.571972，无PENDING。见[run23收据](reports/gate_a_run23.json)。

修复从公开说明书动态约束分析条数和合法ID，Host仍检查完整/重复/意外引用，并明确反馈缺失条款；模型提示区分“全说明书推导”和“限定数据深验”。不增加答案或具体调查路径，不改变数据/说明书/GT/验收。旧两次失败以实际回放保留。原阶段预算、全额逐请求预留、密钥/沙盒边界不变。

[v20有限窗口](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6368824557)准备新增1run/至多32请求，累计24run/276请求；其余模型/角色/输出/重试/金额上限不变，余额不足发送前停止。324项相关回归通过（12.31秒）；新恢复测试的未初始化字段访问已修正，旧轮次越界负例按新上限改为25，未删除或放宽预算检查。5ed56c0相对55d7a0b专门Review已完成，无可操作发现；尚未应用v20或启动run24。run21独立语义NOT_MET仍未被新证据推翻。


### 历史快照：run22复核入口HTTP失败；v19兼容性与恢复修复已审查，待有限运行

目标进度82%，Gate A未完成。run22（3301180a21464a029e8046ff6256359d，manifest15e04d3）完成全部8条款29项草案，9次提议/工具；首次候选复核请求HTTP失败，未产生condition_reviews，未进入调查/负责人/沙盒/验收。终态INCOMPLETE_MODEL_http_failure，9 SETTLED＋1 UNKNOWN；旧HTTP状态未记录，无法补签具体状态/计费为已知。

原账本22run/242请求：240 SETTLED估算¥7.074676＋2 UNKNOWN全额预留¥0.303264=¥7.377940/¥10，无PENDING，剩余¥2.622060。v18已执行并用尽轮次；v19仅准备新增1run/32请求，累计23run/274请求，其余逐请求全额预留、¥10总帽、角色/重试/输入输出/源/权限/验收保持v18不变，余额不足发送前停止，不保证所有32次能执行。[v19有限记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6368524048)。尚未迁移v19或启动run23。

修复：移除官方明确不支持的uniqueItems供应商Schema关键词，保留宿主重复引用拒绝；原生Schema在预留/发送前检查兼容子集，HTTP错误只保留数字状态码、不读错误正文或头。诊断中复现嵌入消息JSON未排序导致检查点重载后请求摘要变化，回归先失败后统一序列化排序修复；原版本和UNKNOWN不重放。原run22上下文重建摘要不等于原载荷，已如实记录，不能凭重建结果认定旧HTTP根因。

315项相关回归通过（12.00秒），覆盖原C3传输、Schema发送前零请求拒绝、恢复账本无重复发送、候选复核及两笔UNKNOWN保留/下一有限窗口。新HTTP事件测试首次误用测试工厂的第五返回值，修正测试夹具后通过，未放宽断言。e6d3047专门代码Review已完成，无可操作缺陷（见gate_a_local_review_e6d3047.json）；run21独立语义NOT_MET仍是最新独立结论，7项P2未验证修复。没有降低语义验收或把审查答案送给业务模型。

### v18准备：有限调用窗口与逐请求完整预留（尚未应用）

目标进度82%。3e52c81候选逐条复核专门Review完成，无可操作缺陷；v18正式manifest启用该模式。新窗口最多新增1run/32请求，累计22run/264请求，ADA提议29、负责人2、格式修正1共享32；run/requirement调用32、金额仍¥3.33，阶段仍¥10。单请求/模型/输出/价格/重试/源/权限/验收不变。251项定向回归通过（11.45秒），包含真实Adapter发送前预算拒绝、剩余次数但余额不足、保留所有历史和UNKNOWN、旧进程计划失效、空账本/PENDING/金额或模型扩权拒绝。

[已发布有限计划](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6367877438)明确改变窗口资金检查方式：调用次数是有限上限，不保证全部执行。每请求仍先在同一账本中原子预留完整最坏¥0.188496，累计占用加新预留超过¥10就停止、不发送；只释放实际结算的预留差额，UNKNOWN全额保留。最多32次全满¥6.031872高于剩余¥3.139260，不能宣称整个窗口已全额覆盖。迁移只许历史账本新增1run/至多32次，且至少能全额预留一条。

v18预算变更1f42932专门Review完成，无新增可操作问题；准备应用原账本、没有run22；当前仍21run/232请求，占用¥6.860740含UNKNOWN，无PENDING。run21完整需求7项P2仍待真实修复验证。历史段落是对应版本快照，不代表当前开关；不合并、不关闭Issue、不启动Gate B/C。

### 2026-10-23 候选需求逐条复核实现，待专门审查及有限窗口

目标进度82%，run21的7项语义问题仍未验证修复。readiness-action-v12新增可选择的clause_requirement_review：完整草案之后逐条款再检查必要性/充分性，模型提交反例、修改/保留理由及完整定义；程序限制当前条款、保留其他定义、重查全部分析引用与版本。调查后refine须逐项记录condition_reviews并引用本轮已观察的源/规则证据；原样定义只能标retained，不能冒称revised。模型理由/存在的证据引用不是语义通过，报告仍semantic_acceptance=false。

238项定向回归通过（10.56秒），包括暂停恢复、跨条款/失效引用/假修订/缺说明/伪证据拒绝、畸形回复有限纠正及原格式修正账本重放。首次合并测试发现同名模块收集冲突，改为唯一测试文件名后执行通过，没有删除断言。run21只读投影诊断最大50685<61440，源哈希未变；不是新真实运行或语义验收。固定说明书/源/规则/GT/验收条件未改，没有向业务模型提供run21审查答案。

正式manifest暂设clause_requirement_review=false：v17累计21run/232请求，原19次ADA提议上限不足以覆盖复核后的真实路线；须先完成专门审查和下一有限预算窗口，再显式启用并用新run验证，不恢复旧终态。原总账占用¥6.860740（含UNKNOWN ¥0.114768），剩余¥3.139260，无PENDING，本次新增业务API调用0。预算及验收标准未改。

**目标进度82%（里程碑估计），Gate A未完成。** run21以b606480运行，完成全部8条款的32项需求、六源调查、关联检验和完整深验需求修订；19次ADA请求/工具后达到预定提议上限，终态INCOMPLETE_CALL_LIMIT。没有负责人批准、沙盒或本轮验收，不能补签旧run16结果。

同一原总账v17累计21run/232请求，231 SETTLED估算¥6.745972＋原UNKNOWN预留¥0.114768=¥6.860740/¥10，无PENDING。v17已应用，轮次用尽；历史费用和失败全部保留。204项回归及d07fe20专门代码Review已完成；run21独立语义审查已完成：完整需求NOT_MET，7项P2待修复，数据就绪UNVERIFIED。运行前自动审批曾因外发范围不明确拒绝；重新读取Issue第5/8节明确授权并核对实际模拟投影后，自动审批复核放行，原脚本仅启动一次。

本轮field_pointer_v2及调查投影在真实流程中越过此前失败点，但没有证明语义完整或Gate A交付。下一步修复通用推导与调查后修订机制，再依据原剩余¥3.139260评估有限后续方案。不合并、不关闭Issue、不启动Gate B/C。见[run21收据](reports/gate_a_run21.json)、[v17代码审查](reports/gate_a_local_review_d07fe20.json)。


## 2026-10-23：run14 批准后额度停止，v11 修复待审查

目标进度76%。[run14](reports/gate_a_run14_incomplete.json)在22次ADA提议及1次owner请求后获得有效方案批准，随后提议额度用尽，未进入沙盒。累计155请求，154 SETTLED估算¥4.110298、1 UNKNOWN预留¥0.114768，总占用¥4.225066，无PENDING。没有改写原失败。

v11让Harness经原Gate/Executor自动执行已批准的版本绑定方案，再强制外部验收、程序报告，不依赖额外模型指令；未知副作用、批准变化、工具/预算边界不变。源发现前新增通用逐条动作/必要输入/草案缺口/无依据假设分析，随后完整修订；模型自查不是验收，不提供案例答案。正式manifest启用这两项，旧manifest路径只保留兼容回归。

127项回归通过（5.37秒），覆盖提议额度耗尽仍执行已批准动作、暂停恢复、批准变化、未知副作用、完整分析不可跳过/漏条/重复/空输入、原总账保全。最初两项测试仍引用旧最新计划及旧全局轮次边界，已绑定保留的v10并按新有限上限检查16次越界；同版本篡改拒绝保留。

[v11有限窗口](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6363652691)：最多新增1run/24请求，累计15run/179请求；ADA提议23、owner2及格式纠正共同受每run24次限制。输入/输出/价格/重试不变，原run/requirement ¥3.33和总¥10保持，阶段最坏¥8.945578。待专门Review后应用，无新模型请求。完整语义仍未满足。

## 2026-10-23：run13 保留失败，v10 修复待专门审查

目标进度 76%（里程碑估算）。[run13](reports/gate_a_run13_incomplete.json) 在 19 次请求后，下一次发送前因输入投影超限停止，无 owner/沙盒/验收；累计 132 请求，131 SETTLED 估算 ¥3.435732，1 UNKNOWN 预留 ¥0.114768，总占用 ¥3.550500，无 PENDING。

新增发现源之前的完整需求复核，模型可修订完整草案但不能签验收；保留初版和全部条件。v10 有限窗口累计 14 run/156 请求，每次保守输入 65536 token/60000 字节，输出/重试/次数/原 ¥10 总预算不变；新增最多 24 次最坏 ¥4.720512，总最坏 ¥8.271012，原 run/requirement ¥3.33 限制仍在。116 项回归通过（4.69 秒），包括真实 run13 失败上下文回放、复核不可跳过/删条/改范围及共享总账迁移不丢历史。最初测试因未创建 fixture 目录失败，已补目录后通过；旧窗口 14 次越界测试现按新 14 次有限上限改为 15 次越界，同版本篡改负例保留。未新增模型请求；待专门审查后应用计划。

# 当前产品任务：Gate A / Issue #30（2026-10-23）

目标进度约76%（里程碑估计，非验收率），Gate A未完成。run12首次取得有效模拟负责人批准并生成真实受限Docker视图；模型跳过独立验收而提前finish，原运行保持未完成。单独事后复核实际产物23项通过，不能补签正式E2E。完整需求语义覆盖仍未通过。

Harness强制产物验收修复及v9有限计划已实现；110项定向回归通过，8202054复审P2已修复，64fddf3限定复审已完成，无新增可操作问题。负责人已批准本次本地审查，旧授权阻断解除。此前P2证据检索截断已修复并完成限定复审。

共享总账12run/113请求，112次SETTLED估算¥2.931742＋UNKNOWN预留¥0.114768=¥3.046510。v9待迁移，最多13run/137请求，即新增1run/24请求，阶段最坏¥6.253294，原¥10总预算不变。下一步完成复审，处理实质问题，再前检和真实run13。未合并、未关闭Issue、未启动Gate B/C。

见[逐项报告](reports/gate_a_issue30.md)、[工作记录](GATE_A_WORKLOG.md)、[运行说明](GATE_A.md)。以下为已保留的工程阶段历史。

# 当前工程阶段：开发基础与本地模型验证准备

## C3 Docker 环境恢复与密钥过滤补证（2026-10-12）

`origin/main` `f77f22c` 已包含负责人合并的 PR #27/#28。已在 ADA 专用、受资源约束的 Colima `ada` 实例完成[真实 Docker 密钥过滤补证](reports/c3_docker_recovery_20261012.md)：17 次 Docker CLI 调用均未继承合成 API Key 哨兵，容器内也无 Key、Docker socket，且只见回环网络接口；合成读回及退出清理通过。Issue #26 先前的 Docker `BLOCKED` 是历史快照，本项现为**实测通过**。Requirement 业务 Acceptance 和生产模型资格仍未通过；产品 Gate A 未启动。

## C3 单次真实合成联调：Issue #26 后续（历史执行快照，2026-10-12）

负责人另行批准本次真实联调总额不超过 ¥10，实际新批收紧为一次、¥0.05；[Issue #26 真实调用收据](reports/c3_issue26_live_20261012.md)记录：固定模型新合同下真实 Proposal 合法、原程序 Gate 通过、合成收据外部验证通过，1 次请求，程序估算 ¥0.009222；新进程无 Key 同 ID 恢复不增加调用，撤销合成批准后拒绝。专门 Review 指出执行提交的本地 GitHub 授权收据可伪造；历史调用前的 Connector 人工核对已记录，但程序独立授权证明不足，后续代码已关闭该入口、改为私有 GitHub 实时认证核对。**Requirement 业务 Acceptance 未执行，Docker 新 Key 过滤实测 BLOCKED，生产模型资格未通过。** 执行基于尚未合并的 PR #27；本次独立 PR 待最终复审与负责人验收，不自动进入 Gate A。

## C3 合同修订准备：Issue #26（历史开工快照，2026-10-12）

PR #25 已由负责人合并至 `main` `a54bc97bf94c016685bdadaaee879ed309241ed5`。Issue #24 的三次付费调用、S00 PASS、C3 `MODEL_PROPOSAL_FAIL` 和程序估算 ¥0.014916 保留为历史。Issue #26 只授权新模型输入合同、离线门控回归和单次 C3 新批准备；新费用授权尚无，状态 `PAID_CALL_BLOCKED_PENDING_AUTHORIZATION`。本轮工作及 Docker 环境检查见[Issue #26 准备记录](reports/c3_issue26_preparation_20261012.md)。本任务 PR/Review 待完成；不能据此宣称真实模型 Proposal、业务 Acceptance 或生产资格通过。

## C3 新工程准备：Issue #22（2026-10-12）

PR #21 已合并为 `main` `9690f73a0e2c402c471ef9d82da36b4d5163f93b`。负责人按 [Issue #22](https://github.com/yuhong-zhang202/ADA/issues/22) 重新授权 C3 的**无付费工程部分**：可替换云端 Adapter、程序侧合成授权／批准与三层累计预算、Mock／假 HTTP 联调及真实调用预算方案。旧 Issue #5 的双本地 4B C-AC-06 仍 DEFERRED，Issue #5 OPEN；C1/C2/C4 合并不表示 C 整体完成。暂定 `qwen3.7-plus-2026-05-26` 仅为 Development Model，未通过生产资格。

本轮离线实现和自检见 [C3 工程与待授权联调](reports/c3_offline_preparation_20261012.md)。**真实 Qwen 请求未获人民币预算及次数授权，状态为 `BLOCKED_PENDING_BUDGET_AUTHORIZATION`；没有新 API 调用。** C3 作者自检、专门 Review 和负责人验收以独立 PR 的实际提交与审查记录为准。产品 Gate A 未启动。下文 Issue #5 和早期 A/B 章节保留当时历史语境；不要据其中旧“C 未启动”字样推断当前状态。

## C 本轮执行：Issue #5 范围已修订（2026-10-12）

[Issue #5](https://github.com/yuhong-zhang202/ADA/issues/5) 保留原双本地 4B 联调要求为历史，负责人已授权本轮连续实施 C1 跨进程恢复、C2 受限 Docker 与外部验收、C4 五路径设计走查；C3 明确 **DEFERRED，旧 C-AC-06 不判 PASS**。正式起点为 `origin/main` `138e6999269303ca95df65b8730d227e48fa8729`，独立分支 `issue5-c1-c2-c4-20261012`；PR #17/#18/#20 仍未合并，实验代码未进入本轮运行时。暂定 `qwen3.7-plus-2026-05-26` 为受控 Development Model，仅是选型决定，本轮没有调用，也不是 Qualified Production Model。

C1 已实现限定的 LangGraph＋SQLite 新进程合成恢复路径，17 个相关测试通过；独立收据记录 Run/Evidence／产物哈希与重复请求无重复影响。收据验证不签发 Requirement PASS。C2 使用既有 Colima `a` 与缓存 Alpine 镜像，六次受限容器尝试完成正反例、网络、资源／超时、路径／链接、异常清理、8 MiB 输出总量限制及容器外验收实测；C4 五路径设计走查已记录实现与缺口。细节见 [C1/C2 自检](reports/c1_c2_execution_20261012.md)和 [C4 走查](reports/c_workflow_walkthrough_20261012.md)。前三轮专门 Review 的八项实质问题均已修复并复测；**最终 head 重审、云端复核与负责人验收尚待完成**。C 整体未验收，产品 Gate A 未启动。

下文 Issue #10/#8 章节与 A/B 历史中的“C 未启动”描述记录的是当时状态；本节和 C 行给出本轮当前状态。

## B 后、C 前的模型资格执行：Issue #10

Issue #10 在独立分支按最终统一 S00/parser 协议重新执行：8B、9B 依序于 cold S00 超时，均未进入资格；两者 Smoke FAIL 后按原规则触发 3B。3B 新 cold/warm Smoke PASS，随后在新资格 Freeze 下从零完成 R01–R08 8×1；R03/R04/R05 出现 Critical Hard Failure，按规则不进入稳定性轮。**本机此次无合格候选**，不改变产品默认模型。旧 Freeze、结果及 raw 哈希保持为历史诊断；新旧身份/资源/逐例证据见 [执行记录](reports/llm_qualification_20261008.md)。C / Issue #5 未启动，PR 待最终 head 专门 Review 与负责人验收。

## B 后、C 前的设计更新：Issue #8

当前 main 已包含 B：PR #7 最终受审 head `6d6493bfff497de01b62f38b2dbc295cdaded469` 已合并为 `030deecfb47ffa9df6ac2d6b27778665082d706b`，Issue #4 completed；B-AC-01～08 经负责人／云端验收全部 PASS。Issue #5 仍 open 且 C 未启动。下文 B 运行经过保留为历史记录，不是继续运行旧模型的授权。

Issue #8 独立分支 `issue-8-reasoning-qualification-design` 最初从 B head 起步；B 合并后，本设计 PR 已 retarget 到 main 并按合并后的 B 基线重新收口。设计职责细化见 [架构 §2.1–2.3](ARCHITECTURE.md)、ADR-034；[集中资格协议](LLM_QUALIFICATION.md) 与 eval-only R01–R08／schema／确定性 evaluator 已准备，软件自检和专门 Review 状态以本设计 PR 六栏为准。设计接受不等于完整 runtime 已实现。

负责人在 #8 明确淘汰两个旧 B 模型；仅正常删除 `qwen3.5:4b-q4_K_M` 与 `qwen3:4b-instruct-2507-q4_K_M`。前后清单、磁盘和 B 证据保持记录见 [清理收据](reports/b_model_cleanup_20261007.md)。B 所有结果、模板／digest、SQLite／数据保留；未来完全复现须重新下载相同权重。

Issue #8 设计提交时的历史状态（已由上方 Issue #10 实测记录取代）：当时新候选只有官方预筛和 Resource Smoke 方案，权重下载／运行 = NO、资格实跑 = NO；当时适配、预算和实跑尚待负责人授权。这些 NO 和待授权描述不表示 2026-10-08 当前状态。C 仍未启动；Issue #5 旧双模型整机负载约定已过时，必须先更新／确认 C 范围，不能按旧计划自动执行。Issue #4 已 completed。

## 以下保留 A/B 工程与历史执行记录

A、B 两组均已通过云端／负责人验收并合并：A 为 PR #6 / Issue #3，B 为 PR #7 / Issue #4。工程验收进度 **2/3 ≈ 66.7%**；分母仅为本阶段A/B/C三组，不表示ADA产品、工时或功能完成比例。C 仍未启动。旧计划日期是历史参考，没有新增承诺日期。

目标：在实际Apple M3、8GB MacBook上建立可复现开发环境与官方数据入口，然后分别验证最小可追踪运行链路和关键机制。任务A/B/C不是产品Gate A/B/C；本阶段是产品Gate A前置准备，不表示完整端到端已跑通。

| 组别／任务 | 交付与验收证据 | 依赖／启动条件 | 状态 |
| --- | --- | --- | --- |
| A：[Issue #3](https://github.com/yuhong-zhang202/ADA/issues/3) | [PR #6](https://github.com/yuhong-zhang202/ADA/pull/6)，受审881677caaa；合并5a80ed69b3 | 云端复核与负责人验收完成 | 已验收合并，Issue completed |
| B：[Issue #4](https://github.com/yuhong-zhang202/ADA/issues/4) | [PR #7](https://github.com/yuhong-zhang202/ADA/pull/7)，最小真实模型只读链路、程序门控、SQLite／证据与独立验收；clean rerun 10例×3次×2模型=60次 | 负责人／云端验收完成 | 已验收合并，Issue completed |
| C：[Issue #5](https://github.com/yuhong-zhang202/ADA/issues/5)／[Issue #22](https://github.com/yuhong-zhang202/ADA/issues/22)／[Issue #26](https://github.com/yuhong-zhang202/ADA/issues/26) | PR #21 的 C1/C2/C4 已合并；旧双本地模型联调暂缓；Issue #26 新合同真实合成 C3 一次请求、Docker 密钥过滤实测完成 | A/B 已验收合并；PR #21/#27/#28 已合并；本批 ¥0.05/1 次授权已记录 | C1/C2/C4 代码已合并，Issue #5 仍 OPEN；C3 宿主侧 Proposal/Gate/产物与 Docker 密钥过滤已实测，业务 Acceptance 和生产资格仍未通过；本次 Docker 补证待独立 PR 审查及负责人验收 |

ADR-033 中的 Qwen3.5-4B 与 Qwen3-4B-Instruct-2507 是已完成的阶段历史候选；B clean rerun 后两者均已淘汰并按 Issue #8 授权删除本地权重。新候选与资格协议见 ADR-034 / LLM_QUALIFICATION；C 不再沿旧双模型范围自动推进。

B真实起始main为`5a80ed69b3da77da3c5f574eb1b61679fb8ae717`，分支`issue-4-minimal-readonly-model-comparison`；A发布基线889a0d5仍为历史。冻结的`PRODUCT_SCOPE.md`不改。既有架构与ADR保持，本阶段按ADR-033暂缓云接口先行。

A验收时证据：两个全新Python 3.12.13隔离环境按最终锁安装，A审查修订后均有29项测试通过；Enterprise固定版本核心数据实际解析；Ollama 0.40.0回环端点可访问且零模型；原Colima a上的Docker最小容器退出0；MaDI必要文件实际配对检查通过，仅回传计数／哈希。以上是A历史记录，不证明完整业务、模型、恢复或隔离通过。

B最终交付：[PR #7](https://github.com/yuhong-zhang202/ADA/pull/7) 已合并。最小真实只读链路、历史主测与 clean rerun 均保留；clean rerun 60/60 完成，Qwen3.5 18/30、Instruct 6/30。最终 head `6d6493bfff...` 专门 Review 未发现重大问题，B-AC-01～08 均通过；详见[报告](reports/local_model_comparison.md)、[历史结果](../eval/results/b_local_models_20261007.json)、[clean结果](../eval/results/b_local_models_clean_rerun_20261007.json)和[Freeze](../eval/results/b_clean_freeze_20261007.json)。模型能力不足与 B 工程验收分开记录。

B补充验收（2026-10-07）：第一次主测保留为historical run，事后修正评分不能满足事前冻结要求。负责人批准以corrected scorer事前完整冻结后从零重跑：Freeze commit `c28c7f9daa7ccc7d37b32d383c0f098664c94258`，UTC 19:32:25建立，两模型新main批次共60/60、无中断／续跑、无缺失／重复，评分与全部SQLite重放完全一致，冻结组件和引用链检查通过；Qwen3.5 18/30、Instruct 6/30与历史修正结果相同。见[新Freeze](../eval/results/b_clean_freeze_20261007.json)、[新脱敏证据](../eval/results/b_local_models_clean_rerun_20261007.json)及报告。原历史文件SHA256不变，不覆盖轨迹或原评分。

B 补证最初只针对实验有效性与 B-AC-06；随后最终专门 Review 与负责人／云端复核均已完成，因此 B 整体验收现已通过。两环境正式前／后各96测试通过，追加收据验证后各99通过；模型实验与软件测试分开，未宣称CI通过。最终 Review 暴露的 Ollama runtime-env 证据边界已通过诚实降级声明处理并闭环，没有重跑模型或改成绩。C 仍未启动。

原阻塞及解除：Docker初次遇到socket长路径和资源压力，后续沿用同一Colima、恢复官方缓存、限制5GiB系统盘后运行成功；MaDI最初因未找到整体许可证暂停，负责人补充限定用途后核对官方基准下载／评估说明及具体文件，完成最小本地配对读取。见[数据记录](DATA_SOURCES.md)与[实际验证](DEVELOPMENT.md)。统一开放许可／商用／再分发权利仍未确认，不能推广为项目总权限。A实现、自检、Review与云端／负责人验收、合并收尾已完成；B结果以其交付PR为准。已批准移出：无。未降低A-AC-05/06。

B 的最小只读链路与两模型比较现已验收并合并；范围外仍包括 C 恢复／隔离实现、付费／云端调用、Web、企业部署、多智能体、产品长期记忆、完整基准评估及BPI全量下载。B 的完成不构成启动 C 的授权；整体设计走查仍无结论。A/B 历史记录及证据限制继续保留。

写入核对（2026-10-07）：首次工具只报`Failed to write file`，没有底层错误码，不能确定该次失败由磁盘或权限导致。随后重试已保存本计划；当时确认目标卷约25GiB可用、目录／文件可写、全文可读取，保留已有内容。Docker历史启动失败不等于当前磁盘仍不足；现有实例的最小容器实测已通过，C的隔离／恢复／整机模型验证仍未执行。

</details>

</details>
