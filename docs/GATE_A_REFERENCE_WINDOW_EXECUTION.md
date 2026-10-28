# Gate A 引用合同有限窗口执行记录

2026-10-28续做。负责人已明确批准“批准调整及有限窗口，按门槛连续推进（建议）”，范围为固定提交[cafe30c的容量决定](https://github.com/yuhong-zhang202/ADA/blob/cafe30cf722c456979356ea4c451b1d7dceaad5b/docs/GATE_A_REFERENCE_CAPACITY_DECISION.md)。原方案文件及旧190k的NO-GO记录保持原字节；本文记录后续授权和实测，不把旧失败改签通过。

## 当前结论

获批200k纠错配置、455请求／60runs增量接线和原账本只读历史桥已实现。相同容量矩阵、中性及正常材料、真实账本副本、真实Docker软件链均通过。固定cafe30c..72d1773的[专门Codex Review](reports/gate_a_reference_window_review.json)已完成，无明确可操作P0–P2；审查者未重跑测试，其旧系统Python辅助导入失败不算验证通过。启动前状态；下述实际结果优先。Gate A约78%为工程估计，未验收。

## 已完成的检查

- [容量](reports/gate_a_reference_window_capacity.json)：原清单SHA `63ec96a143a4e2f97f2817dd27a1e4e7f121317ed4300922bd7983228c418dc4`不变。中性和正常材料两份测量各771项必要请求均通过，保留10%余量、256KiB wire及完整原纠错输入；48项歧义停止未计容量成功。语法极端上界仍未覆盖，真实超限仍停止。
- [总账副本](reports/gate_a_reference_window_copy.json)：原411请求／58runs及¥22.748548占用不变，2笔旧UNKNOWN ¥0.303264保留。十份历史日志只读精确绑定，三次失败保持旧策略。只有副本的plan及plan_amendments改变，二次打开不重复迁移；原总账未改。
- [相关测试](reports/gate_a_reference_window_tests.json)：广域714通过／1失败揭示200k配置仍被旧工厂拒绝，修复后134项受影响检查全部通过。两轮重叠，不累加成独立测试总数。旧1073项是949d0a1核心合同版本结果，不当作本轮重跑。
- [Docker软件全链](reports/gate_a_reference_window_docker.json)：21次软件transport、1次模拟owner，真实受限容器和容器外实际文件检查完成，源不变；锚点收据及只读回放保留。模型及语义评审为软件替身，不是业务PASS。首轮socket不可达失败保留，限定访问现有ADA虚拟机后通过。

## 预算与连续执行门槛

唯一资格最多6请求（5普通＋最多1纠错）最高¥1.990304；独立语义达标后唯一完整Gate A最多38共享请求，最高¥14.938592，owner最多4／纠错最多1已计入。未来44请求最高¥16.928896，加历史累计最高¥39.677444／¥40，余¥0.322556。Stage token总帽不变；不按角色或工作树重置，不释放UNKNOWN，不自动追加。

先专项Review实际差异并关闭实质发现，再固定新freeze、原总账只读preflight、官方价表和安全检查。仅在实际启动shell安全source已指定凭据，输出PRESENT／MISSING，不作连通性请求。原账本通过既有程序追加一次迁移，不能手改SQL。资格保留冻结独立语义标准；通过才全8条款需求、发货深验、自主调查、受约束负责人、可靠编码修复、Docker、容器外验收与报告。不以本轮软件证据代替GA-AC-01～10业务验收。

新UNKNOWN、计费不明、安全阻断、资金或容量不足、不可修合同错误均按原方案停止受影响调用。保持Draft PR #38，不合并、关Issue或启动Gate B/C。

2026-10-28启动核对：固定模型北京官方价格仍为输入¥2／输出¥8每百万token（≤256K）；原账本只读仍411请求／58runs，409 SETTLED、2 UNKNOWN、0 PENDING，指纹与批准基线一致。host-only rubric-v2 SHA256仍为`f3670b30a08d58981d024f7b7a7ccfd95e235ccff8f7b05891098cf7eeffc20e`，不进入业务模型。

## 唯一资格实际结果

run `c0cc14caa8e84ef6a8c93fc58c8680f0` 的5个请求均结算，前4步经程序接受，生成12条未验收草案；第5步最终修订因映射混用编号及多余行停止，终态`INCOMPLETE_MODEL_complete_error_report_required`。没有第6纠错调用、没有最终合格候选、两份正式语义评审或完整Gate A。不是输入容量或预算耗尽。

[零API精确回放与实际费用](reports/gate_a_reference_qualification_result.json)复现原投影和诊断，原总账／日志未变：11计划项／12需求却返回23映射行，12个未知计划项、11个未知目标需求和1个行数全局错误；8192字节反馈保留13／24项，触发不完整报告停止。即使扩大反馈，行数全局错误仍不属于既有引用纠错权限；程序不能替模型删行或猜关系。

本轮实际输入23040、输出20729 token，估算¥0.211912。累计416请求／59runs，414 SETTLED、2旧UNKNOWN、0 PENDING，占用¥22.960460／¥40，余额¥17.039540。原UNKNOWN ¥0.303264不释放，平台账单与token估算分开。资格窗口终止，不能用剩余名额另开run；未启动完整Gate A，进度维持78%工程估计。

原正式freeze规范化SHA `4b57a0ca7d5dd0c8ca35aa0d70861d8dd4a83f5a620c794984b8dfba7e29e53f`及桥收据与副本一致。初次prepare因本地输出目录未建而失败，创建限定目录后prepare／preflight均通过；发生在任何新请求之前。Key同shell加载仅输出PRESENT，未发送连通性请求。

后续[任务拆分离线建议](GATE_A_MAPPING_TASK_SPLIT_DECISION.md)将内容修订与固定编号下的关联选择分离；尚未实施或授权，不在当前失败上自动续费。完整最坏费用须重新测量核算，不能只因账面有余额恢复。

[失败路径专门定向审查](reports/gate_a_reference_qualification_failure_review.json)已完成：根据脱敏实际计数及真实合同代码，确认拒绝符合合同，未发现有依据的主机误判／新引入P0–P2；放大反馈也不能删除多余行。审查者未读原始模型产物、未运行测试、不评价语义质量。新的任务拆分建议尚未独立设计审查，不能称已通过。
