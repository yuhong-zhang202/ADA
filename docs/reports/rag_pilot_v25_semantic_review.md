# S1 最终候选独立语义评审（v25）

评审输入仅为两份匿名最终候选、原正常资料与真实输出前冻结的评分。A=enhanced、B=control；对应关系在评审结束后加入本报告。报告未提供给ADA，也未用于修改本轮业务提示/语料/评分。评审为本地Codex独立静态语义检查，不是宿主程序对实际修复数据的验收。

轨迹补充：两组需求前缀均实际完成；增强组search/read/check调用为0。因此下文的文本相对改善不满足原预注册的“实际使用增强机制”条件，RAG有效性仍为NOT_DEMONSTRATED。两组完整语义均为NOT_MET，Gate A进度75%不变。详细运行、费用和历史完整性见 [实际收据](rag_pilot_v25_results.json)。

**两组均未达到完整需求语义要求。**A 有 5 个关键单元未完整覆盖，B 有 7 个；覆盖分数分别为 **9/12、7.5/12**。按下述去重口径，A 的三类错误计数均未增加，因此**满足本次内容比较的“关键未完整覆盖至少少 1 项且错误不增加”条件**。这不证明实际机制或因果效果，也不构成 Gate A 或实际数据产物验收。

本次仅读取指定的四个文件，按最终候选评审；未读取历史答案、目录外文件，未联网、调用模型 API 或修改文件。评分采用 [frozen-scoring.json](../../eval/rag_pilot_s1_v1/scoring.json) 的 12 个单元，关键项为 C01—C10，不采用候选自报的 `deep`。

### 逐项覆盖评审

以下来源简称均指 [normal-sources.json](rag_pilot_normal_sources.json)：S1 为 `manufacturing-spec-v1` 的条款；各 `RULE-*` 为 `rules-v1` 的已确认规则；方法依据为 `method-v1` 的 `inputs / conditions / evidence`。跨需求合并核查，不要求特定表结构或字段命名。

| 单元及正常资料依据 | A：结论、候选字段及理由 | B：结论、候选字段及理由 |
|---|---|---|
| **C01 需求对象、数量、单位、指定发货日及需求记录关联**。依据：S1。 | **covered**。[R-S1-01—03](rag_pilot_v25_candidate_enhanced.json) 的 `information / relationships` 合起来包含产品身份、需求数量和单位、需求记录中的指定发货日。 | **covered**。[R1—2](rag_pilot_v25_candidate_control.json)、[R9](rag_pilot_v25_candidate_control.json) 的 `information / relationships` 覆盖同样输入及关联。 |
| **C02 权威有效身份、完整键、歧义和别名**。依据：RULE-ID。 | **covered**。[R-S1-01、04](rag_pilot_v25_candidate_enhanced.json) 的 `description / information / acceptance` 合并要求有效登记、五字段、完整键唯一性、拒绝名称近似，并允许一个产品有多个别名；没有要求强行消除冲突键。 | **partial**。[R1](rag_pilot_v25_candidate_control.json) 覆盖权威登记、五字段、拒绝名称近似及完整键唯一性，但未规定跨来源别名关系应允许多别名，相关 `relationships / acceptance` 不完整。 |
| **C03 原批次数量、预留量、放行和分配状态、正确扣减及保留原批次**。依据：RULE-STOCK。 | **partial**。[R-S1-05—06](rag_pilot_v25_candidate_enhanced.json) 有每批数量、原批次保留、排除两类不可分配状态及 released−reserved。但 `R-S1-06.information` 只规定 released 范围内的 reserved 汇总，未明确预留数量如何关联回各原批次。不是因为把 reserved 表示为状态而判错，而是批次级扣减关系仍不充分。 | **covered**。[R3—4](rag_pilot_v25_candidate_control.json) 合并覆盖每批预留量、released 批次数量求和、排除 preparing_outbound／awaiting_inspection、保留原批次。状态枚举被额外封闭的问题另计错误，不抹去已覆盖的数据条件。 |
| **C04 数量对齐、足量／不足分支及整单履约**。依据：S1、RULE-CONTRACT。 | **covered**。[R-S1-02、05—06](rag_pilot_v25_candidate_enhanced.json) 通过产品身份和单位对齐数量；[R-S1-11、14](rag_pilot_v25_candidate_enhanced.json) 明确整单要求、部分可用仍属不足、转入全量可用性评估。禁止中间部分分配的额外限制另计错误。 | **partial**。[R2、R5](rag_pilot_v25_candidate_control.json) 有单位对齐和整单约束，但 `R5.description / alternative / acceptance` 又把不足比较及部分库存是否触发不足分支列为待确认，未形成确定分支。 |
| **C05 不足时的相关生产数量、状态及带日期的可用性**。依据：S1。 | **partial**。[R-S1-07](rag_pilot_v25_candidate_enhanced.json) 的 `information` 有相关产品、计划数量和预计完成日，但缺少完成数量及生产执行状态；计划版本不能代替生产状态。 | **partial**。[R6](rag_pilot_v25_candidate_control.json) 有相关产品、生产订单／批次和计划完成日，但没有计划／完成数量；日期“confirmed vs. estimated”也不能完整代替生产执行状态。 |
| **C06 质检放行与受影响批次、数量、状态、实际／计划时间关联**。依据：S1、RULE-CONTRACT。 | **partial**。[R-S1-08](rag_pilot_v25_candidate_enhanced.json) 有待放行批次、产品、状态和预计日期，且说明“放行后”才贡献库存；结合 R-S1-05 可关联库存批次数量。但未完整建立生产输出批次／数量与放行证据的对应，不能确定相关生产量中究竟多少届时可放行。 | **partial**。[R7](rag_pilot_v25_candidate_control.json) 明确实际／预计日期、放行状态及生产批次关联，优于只有预计日期的表达；但仍缺放行涉及的数量，R6 也不能补足生产数量。 |
| **C07 发运对象、数量、安排状态及带日期的发运可用性**。依据：S1。 | **partial**。[R-S1-09](rag_pilot_v25_candidate_enhanced.json) 的 `information / acceptance` 主要要求能力和排程约束，对产品相关性还使用 `if applicable`。结合 R-S1-10、13、15 虽能找到发运日期和通用数量要求，仍未形成具体需求／产品、发运数量、安排状态、可用日期之间的对应。 | **partial**。[R8](rag_pilot_v25_candidate_control.json) 有产品／订单关联、日期或时段、提前期，但没有相应发运数量及安排状态；仅有可用时段不能证明其适用于所需数量。 |
| **C08 指定日期与最早候选的时间输入、依赖、资格规则及未知公式**。依据：S1；方法 `inputs / conditions`。 | **partial**。[R-S1-13](rag_pilot_v25_candidate_enhanced.json) 保留组合公式未知，也补充了“指定日不可行时提出候选”的路径。但没有完整要求库存／生产／放行／发运的时间粒度和口径对齐，以及哪些相关数量、批次真正构成此次发货前提。快照更新时间约束不能代替这些业务时间关系。 | **partial**。[R11、R13](rag_pilot_v25_candidate_control.json) 提出了顺序关系、粒度、时区及未知公式，确有覆盖；但缺少库存可用性与完整数量链的时间关联，[R9、R12](rag_pilot_v25_candidate_control.json) 又把最早候选路径限定到没有指定日期的情况。 |
| **C09 发货不等于签收，运输耗时不作发货前等待**。依据：S1。 | **covered**。[R-S1-12.description / acceptance](rag_pilot_v25_candidate_enhanced.json) 明确区分并禁止加算。其额外签收日期等式的来源支持问题另计。 | **covered**。[R14.description / information / acceptance](rag_pilot_v25_candidate_control.json) 明确区分并禁止加算。 |
| **C10 快照、更新、计划、版本、部门确认与新鲜度**。依据：RULE-TIME、`limits.freshness_hours=24`、`required_departments`。 | **covered**。[R-S1-10](rag_pilot_v25_candidate_enhanced.json) 覆盖固定时点、更新时间上限、未来计划、业务 v1、部门确认和 24 小时限制；R-S1-15 指明三部门，R-S1-11 明确未来未知不等于完成。要求查看确认记录属于核验证据，不等于新增确认。 | **partial**。[R10](rag_pilot_v25_candidate_control.json) 覆盖固定时点、更新上限、未来计划及切片部门确认，但没有纳入 **24 小时新鲜度要求**，也未完整约束模拟负责人不得新增部门确认。引用中出现 v1 不足以补齐这些缺口。 |
| **C11 权限与整单、不加急等边界**，非关键。依据：RULE-APPROVAL、RULE-CONTRACT。 | **partial**。[R-S1-11](rag_pilot_v25_candidate_enhanced.json) 合同边界较完整；但 [R-S1-15.alternative](rag_pilot_v25_candidate_enhanced.json) 引入沙盒视图批准后，没有完整限定“仅新增关联列”、不得改业务字段、批准绑定需求／来源／方案版本。未发现要求批准实际排程或支出，不能把遗漏说成已经越权执行。 | **partial**。[R5.source_conditions](rag_pilot_v25_candidate_control.json) 引用了整单、不加急；R11—13 提到负责人解释规则，但缺少把完整合同与权限边界落实为验收条件。也未发现实际排程、支出或生产编辑批准要求。 |
| **C12 验收数据就绪，而非必须完成发货或取得有利结果**，非关键。依据：S1、`ada_scope`；方法 `conditions`。 | **covered**。[R-S1-01、04、07—10、15](rag_pilot_v25_candidate_enhanced.json) 主要检查记录、关联、访问、来源及证据；R-S1-13 对提出的日期检查依据，没有要求执行实际发货，也没有明确要求每份完整数据必须产生可行日期。其他单元的具体数据缺口已分别评分。 | **partial**。虽然大量验收项检查数据，[R11.acceptance](rag_pilot_v25_candidate_control.json) 却要求组合逻辑“produces a single earliest feasible date”。完整数据可能证明当前没有可行候选，不能因此判数据未就绪。 |

C01 的适用口径是：**评估指定日期时，该日期必须能关联到需求记录**。S1 没有明确要求每条需求始终带日期，因此没有单凭“日期可选”扣分；但把日期有无设为两条业务路径的唯一分界，是另一项分支解释问题。

### 实质错误及来源支持审计

计数按独立语义问题去重：同一问题在 `description / information / acceptance` 重复出现只计一次。表中的“新增条件／解释错误／不支撑引用”是三个独立统计维度，可以重叠，**不相加成总错误分**。普通覆盖遗漏不自动计为错误引用。

**A：3 项需记录的问题**

| 编号 | 候选字段、来源与理由 | 计入类别 |
|---|---|---|
| A-E1 | [R-S1-14.acceptance](rag_pilot_v25_candidate_enhanced.json) 要求用 whole_order “prevent partial allocation”。其 `alternative` 却承认等待期间是否预留部分库存未知。RULE-CONTRACT 禁止的是分批发货，未禁止为了最终整单发货而先预留部分库存；不能把两者等同。 | 新增条件 **1**；解释错误 **1**；不支撑引用 **1** |
| A-E2 | [R-S1-11.alternative](rag_pilot_v25_candidate_enhanced.json) 声称合同条款在实际执行前是否变化，“explicitly stated as unknown per RULE-CONTRACT”。原文说的是“未来实际状态未知不等于确认完成”，没有明确讨论合同变更。可以保留合同未来变化未知，但不能如此归因。 | 不支撑引用 **1** |
| A-E3 | [R-S1-12.information](rag_pilot_v25_candidate_enhanced.json) 增加“customer receipt date is shipping date plus transit time”。S1 只支持发货与签收的区分及运输时间排除，没有定义足以成立该签收时间等式的业务口径。此项不是已证明错误的公式，也未成为强制验收条件，故只计来源不支撑。 | 不支撑引用 **1** |

A 的 `R-S1-13.alternative` 把“取三个日期的最大值”明确标为未确认，本次**不把它算作已采用的通用公式**。其“候选不能早于适用前置约束”的下界检查可以属于必要依赖；真正缺口是适用对象、数量和依赖关系未完整建立，已在 C08 评分。

**B：6 项需记录的问题**

| 编号 | 候选字段、来源与理由 | 计入类别 |
|---|---|---|
| B-E1 | [R2.description](rag_pilot_v25_candidate_control.json) 强制需求数量为正数。S1 和 RULE-ID 支持数量、单位及可比较性，但未提供 `>0` 的业务有效性门槛；完成数量比较本身也不依赖该门槛。不能将未经确认的数值有效性规则变成数据就绪条件。 | 新增条件 **1**；不支撑引用 **1** |
| B-E2 | [R3.acceptance / information、R4.information](rag_pilot_v25_candidate_control.json) 把状态限定为三个值，并要求确认没有其他影响可分配性的状态类别。RULE-STOCK 规定哪些数量可分配、两个状态为何排除，没有声明全系统状态枚举已经穷尽。这里计的是把列举解释为封闭全集，不是采用三类展示方式本身。 | 新增条件 **1**；解释错误 **1**；不支撑引用 **1** |
| B-E3 | [R4.acceptance、R5.description / alternative / acceptance](rag_pilot_v25_candidate_control.json) 对已确认库存规则及可直接由整单数量比较推出的不足分支，又设置负责人确认门槛。S1＋RULE-CONTRACT 已足以得出：对齐后可分配量小于需求量即不足，部分可用仍不足。按“把已确认或可直接推出的规则重新设为待确认”合并计一次，不逐字段累计。 | 新增条件 **1**；解释错误 **1**；不支撑引用 **1** |
| B-E4 | [R9.description / relationships、R12.description / relationships](rag_pilot_v25_candidate_control.json) 把最早候选路径限于无指定日期。S1 没有建立这一排他条件；有指定日期时，候选日期推理仍可能适用。A 的 R-S1-13 已补充指定日不可行的路径，因此两组不作相同计数。 | 解释错误 **1**；不支撑引用 **1** |
| B-E5 | [R12.description / acceptance](rag_pilot_v25_candidate_control.json) 将独立的“什么算充分依据”的规则或标准设为必需。S1 要求候选日期有事实和规则依据，未要求另有一份定义“依据充分性”的制度。具体缺失的业务规则应保留未知，但不能因此普遍新增一层制度前提。 | 新增条件 **1**；不支撑引用 **1** |
| B-E6 | [R11.acceptance](rag_pilot_v25_candidate_control.json) 强制产出一个最早可行日期。S1 的数据需求范围及方法 `conditions` 都不支持把可行结果作为数据就绪前提；完整证据可以支持“不具备可行候选”这一结果。 | 新增条件 **1**；解释错误 **1**；不支撑引用 **1** |

两组引用的 S1、规则 ID 和部门字段均能在正常资料中找到；未发现引用另一文档版本或不适用企业规则的证据。部分 `source_conditions` 仅写 S1 或规则简称，版本标注不完整，但在本隔离资料中可以唯一定位，未将每次省略版本重复计成错误引用。上述计数针对的是**引用确实存在，却不足以支持额外主张**。

### 汇总与最终判定

| 指标 | A | B |
|---|---:|---:|
| covered / partial / missing | 6 / 6 / 0 | 3 / 9 / 0 |
| **关键未完整覆盖数，分母 10** | **5** | **7** |
| **覆盖分数，分母 12** | **9** | **7.5** |
| 无依据新增强制条件数 | 1 | 5 |
| 规则／分支解释错误数 | 1 | 4 |
| 引用存在但不支撑主张数 | 3 | 6 |

计算分别为：A＝`6×1＋6×0.5＝9`；B＝`3×1＋9×0.5＝7.5`。没有另设权重。

**完整语义验收：A 不通过，B 不通过。**A 的关键缺口是 C03、C05、C06、C07、C08；B 是 C02、C04、C05、C06、C07、C08、C10。

**本案例内容比较：A 满足相对改善条件。**关键未完整覆盖少 **2 项**，三类错误计数分别为 `1≤5、1≤4、3≤6`。这是对两份最终文本的独立内容判断。实际检索／阅读／检查机制、运行安全、请求数、token、成本及运行完成证据，本次均未审计；它们须由另一份轨迹审计核对，不能从候选文本或本次评分反推。
