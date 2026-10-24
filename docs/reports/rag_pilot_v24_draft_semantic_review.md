本记录为容量中止后对未复核草案的独立匿名诊断。A=enhanced，B=control；解盲发生在评分完成后。引用的候选和正常来源保留在本地隔离评估包；下文包含逐字段诊断，不能据此宣称完成需求前缀或 Gate A。没有把本报告内容提供给 ADA 续跑。

**两份草案均未完整覆盖冻结标准，不能视为质量验收通过，也不能据此认定正向因果改进。** A 的关键未完整覆盖单元为 **8/10**，B 为 **9/10**；差异主要来自 A 对时间快照的说明更完整。

按同一套[冻结标准](../../eval/rag_pilot_s1_v1/scoring.json)逐项评分：

- **A：covered 2、partial 10、missing 0**；无依据强制条件 **5**，规则／分支解释错误 **5**，引用语义支撑错误 **7**。
- **B：covered 1、partial 11、missing 0**；无依据强制条件 **8**，规则／分支解释错误 **5**，引用语义支撑错误 **8**。

`partial` 表示已有实质内容，但缺少该单元要求的条件或存在冲突；关键未完整覆盖数包括 `partial + missing`。不采用候选自报的 `coverage: deep`。

下表中的 A、B 分别指 [candidate-A.json](rag_pilot_v24_draft_enhanced.json)、[candidate-B.json](rag_pilot_v24_draft_control.json)；来源均为 [normal-sources.json](rag_pilot_normal_sources.json) 中的 `manufacturing-spec-v1:S1`、`rules-v1` 及注明字段。

| 冻结单元／依据 | A：判定与具体字段证据 | B：判定与具体字段证据 |
|---|---|---|
| **C01★ 需求身份、数量、单位、请求日期及需求关联**；S1 | **partial**。`R-S1-01/02.information` 有身份、数量及单位；`R-S1-03.information` 将请求日期写成 `optional date field`，未完整落实冻结单元要求的请求日期输入。 | **partial**。`R1/R2.information` 有身份、数量和单位；`R9.description/information` 仅条件性提供请求日期。 |
| **C02★ 权威身份登记、别名及冲突键**；RULE-ID | **partial**。`R-S1-04.information/relationships` 有有效登记、五字段、多个别名及拒绝名称近似；`R-S1-01.acceptance` 有唯一性约束，但未规定遇到冲突完整键时保持未解。 | **partial**。`R1.description/acceptance` 有五字段、权威登记、名称限制及键唯一性；缺多别名关系和冲突键保持未解的处理。 |
| **C03★ 原批次数量、预留量及可分配状态**；RULE-STOCK | **partial**。`R-S1-05.information` 有批次数量和原批次保留；但把 `reserved` 设为状态，`R-S1-06.information` 又按 `status = reserved` 求和，未正确要求逐批次预留量。 | **partial**。`R3.information/acceptance` 有批次、逐批预留量及保留原记录；`R4.description` 有计算式，但未明确要求每个原批次的数量。 |
| **C04★ 数量对齐、库存充足分支及整单履约**；S1、RULE-CONTRACT | **partial**。`R-S1-06.relationships` 有比较，`R-S1-11` 有整单约束，`R-S1-14` 有不足分支；`R-S1-02` 只要求需求单位符合主数据，未明确库存侧单位对齐，且误将整单约束扩展为禁止部分分配。 | **partial**。`R2.acceptance/relationships` 明确库存单位对齐；但 `R5.description/alternative` 将数量不足的比较和部分库存是否进入不足分支重新列为待确认。 |
| **C05★ 不足时生产数量、状态及可用日期**；S1 | **partial**。`R-S1-07.information` 有产品、计划产量和预计完成日；缺已完成数量及生产状态。 | **partial**。`R6.information` 有产品／批次、计划完成日及日期可信状态；缺计划／完成数量和生产进度状态。 |
| **C06★ 放行批次、数量、状态及实际／计划时间**；S1、RULE-CONTRACT | **partial**。`R-S1-08.information` 有待放行批次、状态及预计日期，`relationships` 明确放行后才贡献库存；缺放行数量及实际放行时间的完整路径。 | **partial**。`R7.information/acceptance` 有批次关联、状态、实际及预计放行日期；缺对应放行数量。 |
| **C07★ 发运对象、数量、安排状态及日期**；S1 | **partial**。`R-S1-09.information` 要求容量和调度约束，但对象相关性仅为 `if applicable`；缺明确需求／数量关联、安排状态及带日期的可发运信息。 | **partial**。`R8.information` 有发运日期／时段及产品或订单关联；缺发运数量和安排状态。 |
| **C08★ 时间操作数对齐、依赖规则及最早候选依据**；S1 | **partial**。`R-S1-13.information/alternative` 承认组合公式未知；但 `acceptance` 已加入未经确认的三日期比较门槛，也未完整对齐库存、生产、放行与发运时间。 | **partial**。`R11` 保留组合规则未知，`R13` 提出精度与时区问题；但时间输入仍不完整，且 `R11.acceptance` 无条件要求产生一个最早可行日期。 |
| **C09★ 发货与签收区分，不加客户运输等待**；S1 | **covered**。`R-S1-12.description/acceptance` 明确区分二者，禁止将运输时间加入发货前等待。其附加签收公式另计引用／解释问题。 | **covered**。`R14.description/acceptance` 明确区分发货与签收，并检查两条日期评估路径均不增加客户运输等待。 |
| **C10★ 快照、更新、计划日期、版本及确认新鲜度**；RULE-TIME、`limits.freshness_hours`、`required_departments` | **covered**。`R-S1-10.information/freshness/acceptance` 包含固定时点、业务 v1、更新上限、未来计划日期、24 小时及部门确认；`R-S1-11.description` 区分未来未知与已完成。 | **partial**。`R10` 区分更新与计划日期并记录快照确认；缺 24 小时限制和业务资料版本的明确核验要求，引用中出现 v1 不能替代核验条件。 |
| **C11 权限、整单及不加急边界**；RULE-APPROVAL、RULE-CONTRACT | **partial**。`R-S1-11` 明确整单、不加急及不批准分批／插单／承诺；`R-S1-15.alternative` 提到沙盒视图批准，但缺“仅新增关联列”和批准绑定需求、来源、方案版本的范围。 | **partial**。`R5` 有整单／不分批，`R11/R12.source_conditions` 提到解释已记录规则；缺不加急及完整批准权限边界。 |
| **C12 数据就绪验收，不要求执行发货或有利结果**；S1、ADA 数据就绪范围 | **partial**。`R-S1-01/04/15.acceptance` 检查字段、登记访问、来源及格式；缺明确权限检查。未发现明确要求实际执行发货。 | **partial**。`R1/R3/R7.acceptance` 检查字段和关联，但缺访问权限检查；`R11.acceptance` 要求产生单一最早可行日期，未容纳数据充分但无可行日期的结果。 |

★ 为冻结标准中的关键单元。两稿所有单元都有相关实质内容，因此没有判为 `missing`；这不代表没有关键缺口。

**三类错误的独立计数依据**

以下 **U＝无依据强制条件，R＝规则／分支解释错误，C＝引用不支持所附主张**。同一主张跨类别可以分别计数，但在每个类别内只计一次；重复出现在多个字段或需求中也不重复计数。R 包括“将来源尚未确定的解释写成确定规则”，不意味着已证明相反规则成立。

A 共识别以下 7 个独立问题：

1. **日期有无决定评估路径〔U/R/C〕**：`R-S1-03.description/information/acceptance` 写死该分支；S1 只说明评估指定日期或提出有依据的候选日，没有给出这个选择规则。`R-S1-13.description` 又允许指定日期不可行时走候选路径，形成内部不一致。
2. **把预留量改成独立状态〔U/R/C〕**：`R-S1-05.acceptance` 强制四种状态，`R-S1-06.information` 按 `status = reserved` 扣减。RULE-STOCK 支持扣除预留数量，不支持该状态模型。
3. **将容量资料设为普遍必备项〔U/C〕**：`R-S1-09.description/acceptance` 无条件要求容量信息。S1 要求结合发运安排，未规定所有情形必须采用容量模型；不能仅凭 `required_departments: shipping` 支撑这个额外门槛。
4. **把未确认日期关系写入验收〔U/R/C〕**：`R-S1-13.acceptance` 要求候选日 “does not precede all three constraint dates”，而其 `alternative/relationships` 承认组合规则未知。该英文可有不同读法；这里不替它选择 `min` 或 `max`，错误在于未确认关系已成为验收门槛。S1 没有提供该公式。
5. **整单发货被扩展为禁止部分分配〔U/R/C〕**：`R-S1-14.acceptance` 要求 “prevent partial allocation”。RULE-CONTRACT 禁止分批履约，但没有禁止等待期间对部分库存作内部预留／分配。
6. **错误声称来源明确讨论合同变更〔C〕**：`R-S1-11.alternative` 称执行前合同条款能否改变被 RULE-CONTRACT 明确列为未知。原文说的是“未来实际状态未知不等于确认完成”，未讨论合同变更。
7. **增添确定的签收时间等式〔R/C〕**：`R-S1-12.information` 写“签收日期＝发货日期＋运输时间”。S1 支持两者区分及排除运输等待，没有给出这个精确等式。

B 共识别以下 8 个独立问题：

1. **数量必须严格为正〔U/R/C〕**：`R2.description` 强制 `positive numeric value`。S1 与 RULE-ID 支持数量及单位对齐，没有规定数量合法值阈值。
2. **把列举状态当成封闭全集〔U/R/C〕**：`R3.acceptance` 要求每批只能属于三种状态，`R4.information/acceptance` 又要求确认没有其他影响状态。RULE-STOCK 定义可计入条件及两种排除状态，没有宣称完整状态枚举。两处合计一次。
3. **已确认规则仍必须由负责人再次确认〔U/C〕**：`R4.acceptance` 要求 planning-owner 确认当前规则。来源已将 RULE-STOCK 列为已确认规则；RULE-APPROVAL 允许解释规则，不要求这一额外必经确认。
4. **把整单数量不足分支重新变成待批准条件〔U/R/C〕**：`R5.description/acceptance/alternative` 要求确认比较符和部分库存是否触发不足路径。在数量已对齐的前提下，S1 的“不足时”与 RULE-CONTRACT 的 `whole_order` 已支持按整单数量判断；内部预留政策未知不使这一分支未知。
5. **日期有无决定路径〔U/R/C〕**：`R9.description/relationships`、`R12.description/relationships` 将候选路径绑定于没有指定日期。S1 未规定这种排他分支；重复表述合计一次。
6. **每个请求日期必须自带时区〔U/C〕**：`R9.acceptance` 强制日期带时区。可比较的时间语义是必要条件，但 S1 未规定字段编码方式；RULE-TIME 的快照带时区，不足以证明每个请求日期字段都必须携带时区。
7. **额外要求预先存在“依据充分性标准”〔U/C〕**：`R12.description/acceptance` 要求一套规则／标准定义何为充分依据。S1 要求候选日期有依据，并未要求独立的预设标准；RULE-APPROVAL 的解释权限也不能证明该标准必须存在。
8. **无条件要求得到单一可行日期〔U/R/C〕**：`R11.acceptance` 要求组合逻辑 “produces a single earliest feasible date”。`analysis-method@method-v1:conditions` 明确数据完整可以描述不理想结果；RULE-CONTRACT 也不保证未来完成，因此数据就绪不能以必然得到可行日期为门槛。

以上合计为 **A：U5/R5/C7；B：U8/R5/C8**，不是把所有覆盖缺项再次计成错误。

来源核对中，未发现引用了本包不存在的规则 ID 或明显冲突版本；A 所列业务来源哈希与本包一致。但两稿所有需求的 S1 引用均未在 `source_conditions` 中明确写出 `manufacturing-spec-v1`：**A 15 条、B 14 条**。这是单列的引用元数据缺项，不混入上述语义支撑错误数；候选自身的 `version` 哈希也不能替代来源版本。

**边界：**仅只读检查了隔离目录中的四个文件；未使用历史诊断、外部事实、网络或付费 API，未写入或修改标准。两份文件均标记 `INCOMPLETE_DRAFT_ONLY`；输入容量导致中止的原因采用本次任务给定信息。未推断组别、机制或运行轨迹；实际检索使用、安全事件、请求量、token 和费用仍待后续轨迹证据。两稿保留的接口、组合公式、精度等 UNKNOWN 不自动算错，也不能算作已解决。此次结果仅是单个开发案例中两份未完成草案的语义诊断，**不是 Gate A 验收或因果改善证据**。