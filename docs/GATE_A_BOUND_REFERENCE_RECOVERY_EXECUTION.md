# Gate A：绑定原失败响应的有限恢复执行

2026-10-25，负责人明确回复“确认批准”，批准 [ce9d9a5 固定方案](https://github.com/yuhong-zhang202/ADA/blob/ce9d9a53afa86b9be71e584a4ee81325a749fab8/docs/GATE_A_BOUND_REFERENCE_RECOVERY_PROPOSAL.md)。方案原文 SHA256 `eab4f6a7dad3d2a26ab7d1bbc87596dbefb2719f4a81c5049db062dd2cd8387b` 保持不变。此记录区分授权、离线验证、真实运行和业务验收。

## 已实现

复用原前三个成功中性接口及第四个失败响应；重放当前代码的完整投影、冻结配置、原响应和完整主机检查。原 manifest、计价、响应、检查事件及完整 SQL 事件元数据均绑定，不将旧结果改写成新版本运行。第四个 run 的缺失检查点仅由固定中性软件工厂状态初始化，来源与状态同一事务落盘，可重复核验，无业务候选推进。

唯一 `6eaffff9b21d425383657d065fa81797:ada:0:contract:1` 子请求复用 `StageAccountedModel.propose_checked` 和持久化 `repair_once`。父请求保持20k；子请求21k。模型只能重选已存在的错误引用叶子；正文、数组、其他字段保持，随后重新执行原完整检查。原失败事件保留，新结果单独追加。其他中性接口仍只能单请求，原格式纠错软件探针不取消。

只读前检不创建检查点、不登记诊断、不预留资金、不发送请求。已结算子请求可只读重建；未结算、失去依据或已消耗但无结果的唯一槽不能再发送。后续三接口、资格五步＋一次有限纠错、完整八条款37普通＋一次纠错的原门槛不变。两份独立语义审查、受约束负责人和容器外实际产物验收保持。

## 费用与容量

原总账52 runs／397 requests，占用¥22.225138（包含2笔历史UNKNOWN预留¥0.303264），原始全表指纹 `189136e822d907866ef48b11ef2ce1208573bcc371db95f2615d7f1b677b3f73`。追加计划只把累计请求帽444改为445，run帽57、费用¥40、原阶段token帽保持；最多新增48请求／5 runs。全路线完整预留¥17.444432，最高累计¥39.669570，余量¥0.330430。未消费的后续槽始终受保护，结算节省不产生额外重试。

2026-10-25重新查看[百炼官方北京价格](https://help.aliyun.com/zh/model-studio/model-pricing)：固定 `qwen3.7-plus-2026-05-26`，输入不超过256k时输入¥2／百万token、输出（含思考）¥8／百万token。不依赖缓存、赠金或别名折扣。请求输出预留12,298 token，传输重试0。

实际原父响应的完整纠错请求为19,725序列化字节／18,596保守token；21k输入帽的90%为18,900，因此通过10%容量余量要求。payload SHA256 `f374e80e589970f3161772d8a5e161bfea124a1b9f173e98b1b95ca5c6c1affa`。无删减、无正确业务答案输入。

## 运行入口

以下使用既有共享账本定位，不新增另一账本。`--runs` 指向原四个接口日志目录。

```sh
ada gate-a priority prepare-recovery --previous-freeze OLD_FREEZE --freeze NEW_FREEZE --runs ORIGINAL_RUNS
ada gate-a priority preflight --freeze NEW_FREEZE --runs ORIGINAL_RUNS
ada gate-a priority run --freeze NEW_FREEZE --runs ORIGINAL_RUNS --unit priority-interface-repair --resume --execute
```

旧冻结完整保留在新冻结的历史部分；新冻结绑定当前实现和原始材料。真实运行要求提交后的干净代码。启动同一shell关闭跟踪后加载已批准凭据路径，仅检查PRESENT/MISSING，不额外连通性请求；不向容器传密钥。唯一纠错成功后顺序继续 `priority-interface-correction`、`priority-interface-investigation`、`priority-interface-owner`；资格独立审查达标才进入完整八条款。

## 执行前验证记录（2026-10-25）

最终组合[370项相关测试全部通过](reports/gate_a_bound_reference_offline_verification.json)，包含完整初始化只读核验、整入口接续、中断和篡改回归；不与此前重叠计数相加。真实原账本只读前检通过且逐表不变；复制账本的实际适配器／预算／协调器演练通过，唯一假HTTP子响应一次，重复恢复零新增发送，复制账本只读重建通过。该软件演练不构成真实模型纠错或Gate A验收。

最新main仍为 `0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`；ADA专用Docker只读检查返回 `aarch64 29.5.2`。ff68b3c相对ce9d9a5的[专门Review已完成](reports/gate_a_bound_reference_dedicated_review.json)，无确认P0–P2；审查者未重跑测试。最终正式CLI只读前检通过，freeze规范摘要 `cc0e6925262b5a70191fba28eecfc25bb03b3acfb5d3bb556f95e7b7d17f1158`，bridge摘要 `9954da922012908ed7eb183ebe0a56b61185f836c759760ba8ed051ef768201a`；前检当时原账本未改，真实执行尚未启动。该历史前检不能作为业务成功，当时Gate A为75%工程估计，尚未验收。不合并、不关闭Issue、不启动Gate B/C。


## 真实结果：已停止（2026-10-26复核）

[实际收据](reports/gate_a_bound_reference_actual_result.json)：唯一绑定纠错通过，原父失败保留；随后纠错载荷、动态调查、负责人三个接口均通过，七项接口证据准入完成。新增四次真实请求估算¥0.059638。

资格run `f4b3ba5dbd23460ba811bef178333cb5` 实际发出四次请求、估算¥0.193796：规划和两条款草案完成，留下20项初稿；critic返回的顶层reason为718字符，超过明示600上限。原诊断 `maxLength_violated`，终态 `INCOMPLETE_MODEL_nonrepairable_contract_error`。无资格纠错子请求、无最终修订、无独立语义通过；完整八条款、调查、主编码沙盒及外部验收均未开始。

整个新窗口共8次真实调用，新增估算¥0.253434。当前56 runs／405请求，403 SETTLED＋2历史UNKNOWN、0 PENDING；累计占用¥22.478572／¥40，余额¥17.521428，旧UNKNOWN预留¥0.303264保留。原所有历史行验证通过。运行shell已退出并清除其凭据变量，不继续本窗口。

[只读诊断](reports/gate_a_bound_qualification_contract_diagnostic.json)由独立实现审计者和主实现者分别重跑：仅内存替换reason时，其他参数不变，完整程序合同通过并包含5条critic发现。这是反事实定位，不修改原失败、不登记通过、不代表业务语义正确。不能据这次篇幅违规判断Plus不具备需求分析能力。

Gate A工程进度估计77%：七接口门槛完成，业务资格与完整闭环未完成。拟按[审计说明分层方案](GATE_A_AUDIT_TEXT_SEPARATION_PROPOSAL.md)解决这种低价值阻断；该方案和新有限窗口尚未获准，未实施，不会因余额而重新调用。

## 后续方案的独立审核（非实现或业务验收）

[独立设计审核](reports/gate_a_audit_text_design_review.json)对方案SHA256 `d8bb438cdd1cc2dd48ac619f705c243e130e9535450907e884f8a5c21f6182e6` 给出有条件通过，没有未解决的方案级阻断。付费前必须验证：所有写入、读取及重放入口的版本一致；旧资格未用槽永久封存且仅有一个新活动资格；原七接口兼容审计包含第四项完整失败父请求与成功纠错子请求；长说明与可纠错业务错误组合下的完整载荷仍保留10%容量余量。上述条件是实施准入，不是已通过证据；新方案尚未实施或获准运行。

审核者独立核算新资格6次与完整Gate A38次，共44请求／2 runs，最高累计¥39.367468；没有直接读取原总账或业务产物，当前账本实际值由实现方只读核对。负责人需决定接口分层及新累计449请求／58 runs窗口；金额仍¥40，不新增外发类别。
