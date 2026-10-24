# 关系合同离线探针专项审查

2026-10-24，静态审核实际探针、新报告及相关源代码；未提供真实模型产物、评分答案、密钥或新的接口方案。包内绝对路径已转换为仓库相对引用。

结论：**静态核对支持报告的 13 个案例均通过所用 schema 检查、其中 7 个被宿主拒绝；未发现计数或预期错误码错误。**这些拒绝不能全部算作产品缺陷。主要审计覆盖问题在最后一个 mappings 案例。

- **最后一个案例没有测试“宿主保留旧 mappings”。**前面的草拟操作始终提交空 mappings；修复时才显式提交完整 mappings。它证明的是“重新提交的旧引文必须匹配更新后的定义”，不能证明自动保留路径已被测试。宿主草拟阶段确有合并旧 mappings 后重新校验的代码，但该路径没有被本脚本覆盖。[案例构造](../../docs/audits/relation_contract_probe.py:60)、[修复案例](../../docs/audits/relation_contract_probe.py:74)、[宿主保留逻辑](../../src/ada/state/relation_reasoning.py:83)

- **原文引用与条款覆盖是两项检查。**省略号案例违反“引文必须是对应原文的连续子串”；规则替代条款案例的规则引用本身有效，但 operations 不再覆盖 TASK-B。后者只检查条款 ID 是否出现，不证明内容充分，也不说明规则不能作为依据。精确引用已在提示中明确要求。[检查实现](../../src/ada/domain/relation_reasoning.py:88)、[提示要求](../../src/ada/adapters/relation_reasoning.py:9)

- **容量差异属实，是可见契约缺口。**schema 固定允许每批最多 40 条；宿主还扣除已有需求，并为未来每个条款预留一条，因此两例上限分别是 `40−0−1=39`、`40−37−0=3`。预留是明确的保护措施；缺口在于 relation 的上下文和 schema 没有暴露这个动态上限。[schema](../../src/ada/domain/relation_reasoning.py:51)、[容量规则](../../src/ada/domain/requirement_drafting.py:5)、[上下文](../../src/ada/state/relation_reasoning.py:26)

- **critique 存在按类型区分的约束缺口。**schema 对所有 finding 都允许空 `requirement_quotes`；宿主仅允许 `missing_requirement` 和 `uncertain` 为空。提示提到整条需求缺失可不引用，但没有完整说明上述分类规则。这支持“约束未充分表达”，不支持“应取消宿主检查”。[schema 定义](../../src/ada/domain/relation_reasoning.py:43)、[宿主检查](../../src/ada/domain/relation_reasoning.py:146)

- **既有需求范围不可改属于已声明的保护。**修复提示明确要求保留 ID、条款引用及 coverage；宿主据此拒绝 REQ0 从 TASK-A 改到 TASK-B。schema 未逐 ID 编码该约束也是已有注释说明的设计选择。[修复提示](../../src/ada/adapters/relation_reasoning.py:12)、[设计说明](../../src/ada/adapters/readiness_schema.py:19)、[范围校验](../../src/ada/domain/readiness.py:87)

**这 7 条失败路径的状态原子性得到静态代码支持。**脚本捕获 `ValueError` 后比较完整状态；宿主在深拷贝上处理，全部校验通过才写回。成功案例里的 `failed_action_atomic:false` 只是字段的编码方式，不表示成功操作存在原子性故障。[审计断言](../../docs/audits/relation_contract_probe.py:41)、[复制与提交](../../src/ada/state/relation_reasoning.py:66)

本次未执行测试。`native_schema:PASS` 指本地 `c.shape` 对生成 schema 的检查，不是供应商实际执行结果；包内也缺少导入所需的 `catalog.py`、`cloud.py`。结论限于所供代码的静态一致性，不涉及语义充分性、完整运行链路或新契约及付费运行批准。

## 作者处理

将最后案例名称改为resubmitted_old_mapping_quote_must_match_new_definition，明确不覆盖自动保留路径；成功案例failed_action_atomic改为null（不适用）。不改任何判分或宿主行为，再次实际执行13例结果符合预期。审查建议中的其余限制原样保留。
