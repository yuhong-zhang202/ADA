# Gate A 引用合同：离线实施与整体验证

2026-10-26。负责人明确批准了 [a1f53bf 方案](https://github.com/yuhong-zhang202/ADA/blob/a1f53bfe43b51edfb9a870d3aa9965edb779909a/docs/GATE_A_REFERENCE_CONTRACT_PROPOSAL.md)的离线实现、整体验证和专门 Review。本轮无百炼调用、无凭据加载、无原总账修改或新运行授权。Gate A 工程估计约78%，不是验收比例。

## 当前结论

新版本 `requirement-anchors-v1` 已实现，完整软件流程走通；**目前不能启动付费验证**。原容量门槛没有通过：最大计划＋每 finding 八个内容引用＋8192字中文审计说明的两种完整原 wire 纠错请求，分别需要173,300／175,150保守token，超过190,000额度保留10%后的171,000。失败不因其只是压力情况而删除。固定949d0a1的专门 Review 已完成，无可操作P0–P2发现；最终检查证据见下文。

这是新增接口和流程的工程验证，不是 Plus 语义质量结论。最近真实资格仍为 `dd269a9c2d3945b0b5f150a7047cc2e8` 的原失败，未被新规则重签。

## 实现与合同矩阵

策略只从可信 manifest 选择；缺省为 `content-references-v1`，未知版本拒绝。模型、薄接口绑定、账本读取、纠错、Graph、交接与回放检查同一版本。现有正式运行配置未选择新策略，也未增设新预算窗口。

| 环节 | 新检查及保留规则 | 证据与明确边界 |
|---|---|---|
| 计划 | 正常来源、条款、同响应operation ID、唯一性和覆盖；可计算引用域完整公开，缺行不代填 | `test_reference_contract_diagnostics.py`；完整权威校验仍必经 |
| 草案 | 已有与同批新需求、依赖／自指、mapping及原wire坐标；合并后再验证 | 同上及既有mapping回归；不预猜模型将生成的内容 |
| 复核 | `requirement_anchors`绑定整条当前需求的原文、版本与哈希；内容targets继续绑定实际字段。两类合计≤8，锚点不重复，非法target不会被锚点掩盖 | `test_reference_anchor_domain.py`、`test_reference_wire_schema.py`；标准jsonschema 4.25.1实测实际wire合法三元组，含不同长度的交叉组合 |
| 复核分支 | missing_relation至少一个锚点或内容target；unsupported_condition必须内容target；另两类允许无引用。空列表无内容分支，空候选数组maxItems=0 | 不使用空enum／空anyOf／not捷径。未能确定唯一anyOf分支时仍停止；没有承诺所有无效引用都可纠正 |
| 修订 | 重新验证冻结critique及receipt；实际改变、逐finding disposition、ID／scope、所有新旧合并后的targets重验 | 新锚点不自动变成“修复完成”；旧批准与验收失效；`test_reference_contract_diagnostics.py`及Graph集成 |
| refine | 在原policy许可后，从公开ID与E别名定位条款、依赖、notes、当前版本访问；局部修复后完整requirement_transition复验 | `test_readiness_reference_checks.py`。错误阶段、已修订和未知顶层证据若先被policy拒绝，仍终止，不为纠错绕过policy |
| 调查与对齐 | 新策略对source／target／filter／keys／target_keys提供明确的原输入错误路径，最多32条／每路径256字节，只定位并停止、不提供替换域；版本与原权限仍先验。deep/check集合、identity依据与获准held绑定保持原检查 | `test_source_reference_checks.py`、`test_reference_tool_authority.py`。实测空表inspect与稀疏行短路原语义保留；撤权与冻结失败原样停止。非法计划在owner与Docker均0调用时拒绝 |
| owner与沙盒 | actor、scope、document、批准版本保持原权威检查；owner无纠错额度；实际文件继续由容器外检查 | 同上和真实Docker软件探针；模型与语义评审为明确替身，不签业务PASS/FIXED |
| 恢复与交接 | 原wire不改；纠错child与parent、policy、receipt、原投影重建；版本篡改拒绝；候选供独立评审读取 | `test_reference_policy_handoff.py`、`test_reference_contract_correction.py`；临时SQLite重开／只读导出不发送 |
| 历史 | 七个真实接口、原纠错parent/child、三个原失败按旧策略精确重建；最新失败的payload/schema/diagnostic原样 | [只读历史收据](reports/gate_a_reference_history_release.json)，10份运行日志及原账本、freeze文件和表前后哈希一致 |

有限纠错的次数、角色、动作白名单及五种局部编辑模式不变。未知锚点在可唯一诊断的分支中可由模型显式重选；程序不排序、不选答案。歧义、空域、缺行、无法满足的重复、过期权限、反馈截断和坐标不确定仍停止。外部语义评审继续检查引用是否真正支持需求。

## 检查记录

- 作者广泛自检初次1004项中1003通过、1项发现旧nonthin返回usage对象同一性回归；已恢复旧路径原样返回，随后264项相关检查通过。最终提交949d0a1的1073项相关回归全部通过（232.89秒），含新增来源定位、旧模式和全流程。各组数量重叠不得相加。[测试收据](reports/gate_a_reference_tests.json)
- [真实Docker软件链](reports/gate_a_reference_docker_release.json)：21次软件transport响应、1次模拟负责人，经过独立需求／验收两个暂停点，实际沙盒文件与容器外检查通过，源文件不变。第一次受当前命令沙盒的Docker socket访问限制而未执行成功，限定升级访问后成功；未改变容器安全设置。
- [固定容量清单](audits/gate_a_reference_capacity_manifest.json)在首次测量前冻结，SHA256 `63ec96a143a4e2f97f2817dd27a1e4e7f121317ed4300922bd7983228c418dc4`。保留40需求、原三类计划、2／8条款、完整原wire纠错、三种锚点／target组合、后续22次调查及owner。48种无法安全确定分支的纠错情形单列终止，未计为容量通过。
- 首次容量报告保留夹具遗漏新必需receipt、并行源码变化等离线证据问题；补齐receipt不改变数据几何。第二次报告如实保留实现变化和两项容量失败。稳定版本最终报告不得覆盖它们。
- [最终发布版本容量报告](reports/gate_a_reference_capacity_release.json)：测量前后实现hash一致；207普通请求全通过，564可纠错请求562通过／2失败，48歧义停止未计通过；保留NO-GO。
- 语法极端上界约2.48–4.23 MB，明确容量不覆盖；即使必需路线通过，也不能声称任意合法输出均能容纳。
- 标准JSON Schema只作开发依赖，锁定4.25.1；产品运行仍保留自身完整权威校验。
- [专门Codex Review](reports/gate_a_reference_review.json)检查实际`a1f53bf..949d0a1`差异、相关调用和测试／证据摘要，结论无可操作P0–P2发现。审查者没有重跑测试，明确保留容量NO-GO及未做语义验收。本轮没有遗留审查意见；后续仅文档与证据提交，生产实现未变。云端阶段复核和负责人验收未完成。

## 预算与后续决定

[只读核算](reports/gate_a_reference_history_release.json)：411请求／58 runs，409 SETTLED、2旧UNKNOWN、0 PENDING；占用¥22.748548，余¥17.251452。旧UNKNOWN ¥0.303264保留。原批准帽仍451请求／59 runs／¥40；本轮不改。

若之后另批一次资格≤6＋完整≤38，同原额度未来最高¥16.888896，累计¥39.637444；需要总帽455请求／60 runs。**当前190k纠错容量未通过，此金额够用不代表可启动。**

一个最小候选调整仅将现有纠错请求输入帽190,000增至200,000，不增加纠错次数、运行步骤、输出额度或验收放宽。已测最大175,150需要至少ceil(175,150/0.9)=194,612；200,000允许180,000，保留原10%门槛后余4,850。按输入¥2／百万token，两次潜在纠错共增加最高¥0.04，未来最高¥16.928896，累计¥39.677444，余¥0.322556；累计输入8,517,370仍小于原8,581,743。这里只是原payload的容量与预算算术，未实施200k配置，未改总账，未获得付费授权；如采用须重验正式接线、完整请求和预算副本。2026-10-26已重新核实固定模型北京地域的[官方价格](https://help.aliyun.com/zh/model-studio/model-pricing)，输入≤256K时为输入¥2／输出¥8每百万token，不采用别名限时折扣、缓存或赠金；实际发送前还须核实。

下一步具体范围及停止条件见[待批容量与有限窗口决定](GATE_A_REFERENCE_CAPACITY_DECISION.md)。本次获批离线工作已交付明确NO-GO；200k不是已通过结果，也不是启动命令。

GA-AC-01～10不变。完整需求语义、实际自主调查、可信编码修复及本轮实际业务产物验收仍未完成。PR保持Draft，不合并、不关Issue、不启动Gate B/C。
