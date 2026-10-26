# Gate A 审计说明分层：授权与执行记录

2026-10-26，负责人明确回复“批准方案及审核条件，按门槛连续推进（建议）”，批准 [a10e3f7固定方案](https://github.com/yuhong-zhang202/ADA/blob/a10e3f766e7130ce7f7d2f5fc9b25f1ac4194ea7/docs/GATE_A_AUDIT_TEXT_SEPARATION_PROPOSAL.md)及[四项独立审核条件](reports/gate_a_audit_text_design_review.json)。原方案SHA256 `d8bb438cdd1cc2dd48ac619f705c243e130e9535450907e884f8a5c21f6182e6` 保持不变。

批准范围：完成全流程离线实现、历史兼容审计、容量验证和实际差异专门Review后，只新增一次资格验证（最多5普通＋1纠错），两份独立语义审查达标才启动一次完整八条款Gate A（最多37普通＋1纠错）。最多44请求／2 runs；累计帽¥40／449请求／58 runs，不自动追加。旧405请求、56 runs、¥22.478572占用和两笔UNKNOWN全额预留保留；最高累计¥39.367468。

## 当前状态

实现、离线验证和专门Review已闭合；唯一新资格实际发出2请求后，因重复关系映射触发不可修合同错误而终止。原总账按批准方案迁移，旧记录保留；没有纠错子请求或额外重试。Gate A工程进度估计仍约77%，没有新的业务资格、主编码修复或容器外验收。

新策略 `action-audit-v2` 由可信manifest与adapter绑定，只把动作顶层reason的600字符上限改为审计提醒，非空、全文保留及原输出资源上限不变。工具、业务参数、嵌套业务文字、引用和权限保持硬校验。v1构造器、请求和失败按原规则回放，不追认旧718字符响应为通过。

全路线只读检查同时发现两处原有规则未充分公开：澄清问题实际限制为1～20项、每项1～800字符；关联键要求非空且来自已知字段、两侧同长。新版投影公开这些现有约束，没有新增业务规则或放宽主机检查。

## 四项门槛的证据边界

- 版本传播：普通提议、负责人两入口、纠错父子、原请求重建、持久事件、恢复及独立需求审查回放都绑定版本。原候选继承路径仍为历史功能，新窗口禁止candidate_lineage，不扩展为继承旧答案的路线。
- 唯一后继：原七接口和失败资格共8个历史run永久失去新增调用权，旧资格未用普通／纠错槽封存；历史费用继续计入，只允许一个新活动资格和一个完整run。新终态不能继续请求。
- 历史兼容：只读重建七项实际旧接口；第四项包含原失败父请求、受限纠错计划、成功子响应及完整主机检查。另以新版解释比较实际动作、业务状态和权限结果，明确是旧v1兼容证据，没有声称七次新v2供应商调用。
- 容量：保留完整父请求、候选和错误反馈，测量长中英文说明与可修引用错误组合；正常输入、可完成路线压力和额外不可达压力分开报告。实际超限仍停止，不裁剪业务信息、不提高原帽。

已发现并处理的实现问题包括：审核条件需绑定完整文件SHA；只读日志打开不得创建锁或使用可写SQLite；资格完成后必须在写会话冻结候选，后续只读导出不能偷偷写日志；旧非thin解析行为必须保留；v2入口拒绝重复JSON键；审计警告也须从原响应重建核验。具体测试、稳定源码版本、容量结果与专门Review收据在完成后追加，不把当前实现状态写成已验收。

凭据加载方式及外发范围沿用已批准边界。测试只使用明确替身和临时数据库，原数据只读。后续真实执行前再核官方价格、原总账、最终源码和Docker；不发连通性测试，不合并、不关闭Issue、不启动Gate B/C。

## 最终离线验证（专门Review前）

同一源码快照的592项适用测试全部通过，65.45秒；不与历史重叠测试相加。[测试与源码哈希](reports/gate_a_audit_text_offline_verification.json)。[真实历史副本演练](reports/gate_a_audit_successor_copy_verification.json)验证只在副本追加一次计划迁移、永久封存旧槽、唯一新资格、终态不可再发及恢复零发送，原405请求／56 runs／¥22.478572完全不变。软件夹具中的模拟终态不记为业务运行。

[完整容量测量](reports/gate_a_audit_text_capacity.json)使用正常获准材料和中性40需求压力候选，覆盖25个普通请求、80个完整纠错包络。所有可完成路线包络均保留10%余量；24-query分支虽容纳但剩余槽不足以完成，27-query加旧拒绝重提的额外压力仍超限并由实际适配器拒绝，不计作可完成路线通过。有限压力验证不能保证任意合法模型输出都容纳，更不是语义验收。

[独立接线检查](reports/gate_a_audit_successor_integration_review.json)发现的三项实质问题已修复并回归；它不是专门Codex Review，部分哈希为检查时快照。最终差异仍须专门审查。[全路线约束清单](reports/gate_a_audit_full_route_limit_inventory.json)保留31类规则和两处原有规则公开不足的修正。

2026-10-26重查[官方计价](https://help.aliyun.com/zh/model-studio/model-pricing)和[输出参数口径](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)：北京固定快照在输入≤256k档为输入¥2、输出含思考¥8／百万token；max_completion_tokens覆盖思考及回答，额外10token仍计入预留。未采用优惠、缓存或赠金；[核价收据](reports/gate_a_audit_text_price_verification.json)。

## 专门Review首轮

`de59556031056722a20aa6d3185b218751fec95d` 相对 `a10e3f7` 的专门本地Codex Review已完成，发现一项P2：负责人回复的审计警告位于工具observation.usage，回放未与原已结算owner响应核对。当前在付费前修复并补篡改回归；[首轮原意见](reports/gate_a_audit_text_dedicated_review.json)保留，不把592项旧快照测试当作修复后证据。

运行环境只读前检：2026-10-26远端main仍为`0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`。默认Docker socket不存在，但程序绑定的ADA专用`colima-ada`正常，Docker29.5.2、linux/aarch64，固定Alpine摘要镜像已存在且为arm64；未更改默认上下文、未拉取镜像或启动容器，不计作真实业务沙盒验收。

P2修复后54项相关回归通过（10.34秒，其中21项新增）；不得与旧592项相加。两入口从当时action、plan和正常规则重建owner请求，由原结算响应重新生成审计元数据；覆盖计数差异、独立恢复首停/继续、负责人回复后工具失败、完整软件Graph及恢复零发送。没有新持久字段或模型输入。当前源码哈希下容量和真实账本副本复核再次通过，原账本不变；正在提交修复后的定向专门Review，业务调用尚未开始。

定向专门Review已完成：`433428acbda32143fa5d83d0838fcfcedd348ac4` 相对 `de59556`，session `01a17971-e42c-7060-bfd5-5bf84e4b4501`，明确原P2已解决，无新实质发现；审查者未重跑测试。[完整审查链](reports/gate_a_audit_text_dedicated_review.json)。四项离线条件闭合，允许进入已批准唯一资格，仍不等于业务资格或Gate A通过。

## 本窗口实际结果：资格未完成

执行head `45fb698`；新run `f950c3e0b5f1482283d6a8219b263dd6`。第1请求规划被接受，第2请求产生10项未接收候选需求；完整host校验在`relation_mapping_duplicate`处拒绝。终态 `INCOMPLETE_MODEL_nonrepairable_contract_error`，phase `relation_draft`、done=true；没有纠错子请求、最终需求、独立语义审查、完整run、沙盒或新实际产物验收。付费shell已确认退出，凭据随shell退出卸载。

两请求全部SETTLED，新费用估算¥0.100724；累计407请求／57 runs，405SETTLED＋2旧UNKNOWN、0PENDING，占用¥22.579296／¥40，余额¥17.420704。旧UNKNOWN预留¥0.303264完整保留，没有新计费不明。[逐请求与总账收据](reports/gate_a_audit_text_actual_result.json)。本窗口剩余槽不自动变成新run或重试权。

只读原请求重建与完整validator重跑定位：wire schema无错误，顶层reason210字符；10条mapping行只有6个唯一item_id，其中REL-06被分成5条、各选1个不同target。唯一ID规则原已明确写入模型共同提示，host与公开规则一致；JSON schema不能单独表达当前这种跨行按字段唯一性。不能把这次失败说成旧reason长度或容量问题，也不能据此判定需求语义不完整／Plus不具备推理能力。

只在内存按item_id归组、保留所有明确选择的target、不修改任何需求／规则／来源／关系选择时，最大5个唯一targets仍在原1～8帽内，完整host检查通过；原响应、失败、账本、journal均未写回。这是定位表示方式问题的反事实证据，**不是已实施修复、正式候选通过或语义验收**。[只读诊断](reports/gate_a_audit_text_qualification_diagnostic.json)。

Gate A工程估计仍约77%，GA-AC-03/05/06/07/08所需新业务闭环仍缺。本方案第3节明确“除顶层reason外，本次不修改其他限制”，第4节要求不可修合同错误停止；若引入新的程序表示规范化，须另行确认接口行为和受审有限窗口，不能继续已失败run。

已形成[关系映射表示规范化的离线建议](GATE_A_MAPPING_REPRESENTATION_PROPOSAL.md)，独立设计核查有条件通过。当前只请求先离线实现／验证／Review，不申请立即付费。若未来维持6＋38规模，最高累计¥39.468192仍在¥40内，但须新受审窗口和451请求／59 runs上限；不能因余额足够自行执行。
