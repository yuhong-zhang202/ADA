# Gate A 全面接口一致性核查与有限重新校准

**后续实测：校准失败；新增自由文本pattern已离线撤回，详见[真实结果与兼容性修订](GATE_A_COMPREHENSIVE_CALIBRATION_RESULT.md)。下文保留校准前核查范围，不能作为实测通过结论。**

负责人于2026-10-24批准：累计¥40内重新校准；先全面核查模型接口与程序校验一致性，通过后继续原正式对照。授权及有限执行边界：[Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6388582986)。Gate A 75%是工程估计，不是验收通过率。

## 审查范围及原则

覆盖规划、S1起草、S2起草、独立上下文复核、全局修订，以及诊断与8条款扩展路径。检查的是公开合同、实际序列化/native schema、程序 shape 和状态校验之间的关系；不根据评分答案修改业务策略。

两类规则必须分开：已知状态和字段类型可提前约束；同一次输出新建对象之间的引用、合并后的数量/唯一性、实际修改及业务语义仍须程序或独立评审判断。不能声称所有schema合法输出都应被程序接受，也不能为了实现这种表面一致而删除状态校验。

| 范围 | 模型可见规则及接口 | 程序最终检查 | 核查结果 |
|---|---|---|---|
| 全部阶段 | 全字段、类型、长度/数量、非空白文本；来源ID枚举 | shape、正常来源分类/版本/哈希 | 原非空白规则缺口已补；方法资料不成为业务依据 |
| 规划 | clause_refs与source_ids分离；全条款覆盖；全局唯一计划ID；operation_ids引用 | validate_plan、bind_basis | 同输出集合覆盖/唯一性/引用需动态检查；已完整写明 |
| 两轮起草 | 当前条款/coverage、动态剩余额度、禁止旧ID；已有与同批依赖 | append_clause_batch、DataRequirement、validate_mappings | 老ID现由native排除；同批ID、指针实际长度及依赖由host确认 |
| 复核 | 固定需求哈希、finding条件分支、已有需求ID及实际列表长度、scalar/null | validate_critique、bind_target | 已补实际ID与长度限制，空列表不可引用；不暴露先前计划 |
| 修订 | 固定三哈希、旧ID的coverage/引用集合、逐项disposition、accept至少一个affected ID | apply_repair、validate_revision/scope | 补静态约束及合并数量/实际变更/依赖/完整映射规则；保留动态拒绝 |
| 所有引用 | 明确唯一性、指针零基整数、禁止空列表/未来对象 | 来源/计划/需求/映射/问题/处置逐层校验 | 不猜测、不自动改写模型选择 |
| 失败/恢复 | 零格式和传输重试；一次校准；固定冻结版本 | 原子应用、不可变终态、原账本、版本门控 | 失败原文/费用/终态保留；不能用重放续费 |
| 传输/权限 | 固定Plus、原限额、当前资料及权限 | ReadinessModel、RelationModel、StageLedger | 截断/用量/权限/版本/预留沿用权威校验，实际提供商兼容性待校准 |
| 公平性/评分 | O原流程；N公开结构约束；同模型、业务、逐位置额度 | 配对顺序、冻结、评分隔离 | 不把新接口检查当作语义通过；验证案例须在新冻结后独立准备 |

35组中性对照向量用真实程序执行，另用标准JSON Schema验证器检查实际native结构；动态约束预期允许“native通过、host拒绝”，报告逐项标注。失败执行检查状态不被部分修改。附加真实graph、CLI、账本、权限、截断和恢复测试提供跨模块证据。

列表长度约束最初逐需求展开时，压力复核输入92,260保守token超过100k上限所需10%余量；离线合并相同长度/字段约束后通过。不提高上限、不删除任何约束或业务内容。历史34需求仅用于容量，绝不作为新模型种子。

## 有限运行与累计预算

原账本保持47 runs/391 requests、¥22.057202占用，包括两笔历史UNKNOWN共¥0.303264。新单位`relation-v2-comprehensive-calibration`，最多5请求；随后原6对照×5、4诊断×1、条件性完整8条款11请求，共最多50请求/12runs。有限累计上限59runs/441requests（旧439与剩余完整分支相差2）；输入/输出累计额度及¥40不提高。

新窗口最大预留¥15.199200，所有分支理论累计¥37.256402；完整8条款仍需质量合格且额外保留原后续预算¥11.338592，因此不是保证所有分支资金准入。只做一次校准，零格式纠正/传输重试/正式重启。新UNKNOWN、计费不明、安全或资金不足停止受影响调用。

只增量修改计划和授权记录；不修改历史runs/requests/pricing/results。旧四次校准的run和终态哈希全部锁定；旧单位不能被复活，也不能为新正式对照提供准入。新校准成功必须属于同一个最终workflow冻结版本。

## 证据与状态

- [标准native验证向量](reports/relation_comprehensive_native_checks.json)：35组，显式区分native和host预期。
- [实际素材与历史压力容量](reports/relation_comprehensive_capacity.json)：四类场景，零API。
- 新预算及CLI测试：`test_relation_v2_recalibration.py`、`test_relation_recalibration_runner.py`，临时合成账本，含完整50请求与终态重放。
- 固定版本回归187项通过（20.56秒）；此前一轮186通过/1失败因测试期间作者修改源码触发冻结校验，停止编辑后完整重跑通过，不放宽断言。
- [专门代码审查](reports/relation_comprehensive_code_review.md)：8ce6d23相对4eced19，无可确认实质发现，静态审查未独立重跑测试。
- 原历史只读备份的增量迁移与全部历史行守恒验证通过；原账本迁移及付费校准待执行。
- [O组五个实际序列化请求保持相同](reports/relation_comprehensive_o_equivalence.json)。本文件不是启动凭证或验收结果。

原GA-AC-01～10承诺不变；需求语义与实际数据产物尚未获完整独立验收。不合并PR、不关闭Issue、不进入Gate B/C。

2026-10-24启动前重新核对官方[价格](https://help.aliyun.com/zh/model-studio/model-pricing)与[输出参数](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)：固定北京快照输入¥2/百万、输出¥8/百万，输出含思考并预留10token误差。[结构化输出支持表](https://help.aliyun.com/zh/model-studio/qwen-structured-output)支持anyOf/allOf/not/if/then/pattern，不支持uniqueItems/contains；实际provider兼容性由校准验证。
