# Gate A 优先交付：运行与停点交接

2026-10-26当前授权：[审计说明分层执行记录](GATE_A_AUDIT_TEXT_SEPARATION_EXECUTION.md)取代下文旧窗口的计数和启动方式。负责人批准先闭合四项离线条件和专门Review，再唯一新资格5普通＋1纠错、两份独立语义达标后完整37普通＋1纠错；累计¥40／449请求／58 runs。旧405请求、56 runs、失败资格和UNKNOWN保留。新入口为 `prepare-audit-successor --previous-freeze <原bound冻结>`，不是重新调用普通prepare或旧prepare-recovery。原八run目录和共享总账必须沿用；首次真实execute才追加受审迁移。

本轮新资格完成时先在写会话冻结候选；`review --kind qualification --review-operation export`只读，缺freeze则拒绝。导出是权威host packet，并非匿名首轮包：先另行派生仅含完整最终需求和正常材料的匿名视图给两个独立评审，之后才给轨迹；原packet/hash用于最终报告绑定。评分不回传业务模型。两份完整原始报告登记begin/complete后才admit；完整run后续仅resume，不再新建。

以下2026-10-25叙述是历史记录，不是当前窗口状态。

2026-10-25追加授权：负责人已明确“确认批准”[绑定原失败的有限接续](GATE_A_BOUND_REFERENCE_RECOVERY_EXECUTION.md)。新增 `prepare-recovery` 入口保留原四响应及原检查，唯一第四父请求21k纠错后接续原路线；累计帽改为445请求，仍57 runs／¥40。下文51新增／444累计为此前已终止窗口的历史值，本次以新执行记录为准。

2026-10-25最新：负责人已明确批准[有限恢复](GATE_A_PRIORITY_AUTHORIZED_WINDOW.md)，运行前授权/源码审查/只读前检完成；真实七接口在第四项 `relation_mapping_coverage` 失败后停止，不能继续本窗口。前三项通过，后三项未运行；资格与完整Gate A未启动，进度仍75%。[实际运行与费用](reports/gate_a_priority_live_interfaces.json)保留原结果。下述固定顺序和停止标准未变；离线引用诊断修复及专门Review已完成（[结果与限制](GATE_A_PRIORITY_INTERFACE_RESULT.md)），不赋予新run或纠错槽位。

## 准备及只读前检

`gate-a priority prepare` 准备冻结材料；`preflight` 核对材料、代码、权限和原累计账本，输出缺项。两者不发模型请求、不迁移账本；准备成功不等于准入。独立冻结资格案例及评分材料，保持评分与业务模型隔离；先完成[验收能力缺口核对](reports/gate_a_acceptance_capability_audit.md)，确认哪些条件可验、哪些需要有证据受阻。新代码专门审查及其必要修复闭合后，才提出恢复付费的最后决定。

仅列无付费操作示例。变量均为待填写的材料路径占位，`NEW_FREEZE_JSON` 必须是新输出；不要直接执行占位示例。CLI 自行定位原共享账本，不指定新账本：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. \
  /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/ada gate-a priority prepare \
  --freeze "$NEW_FREEZE_JSON" --environment "$AUTHORIZED_ENVIRONMENT" \
  --corpus "$FROZEN_METHOD_CORPUS" --grants "$FROZEN_GRANTS" --enterprise gate-a-synthetic
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. \
  /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/ada gate-a priority preflight \
  --freeze "$NEW_FREEZE_JSON"
```

实际材料位置为 `.local/gate-a-priority-offline-20261025/`：`freeze-final-materials.json`、正常 `qualification/case.json` 和资格知识目录；隔离 `qualification/host-evaluation/` 只供评估侧使用，不出现在任何运行参数或业务提示。冻结摘要、独立会话记录和原失败保留于[材料收据](reports/gate_a_priority_qualification_preparation.json)。

`prepare` 的 `--qualification-case`、`--qualification-corpus`、`--qualification-grants` 三项必须同传；缺三项时保留资格阻塞。本页不提供付费 `run` 命令。

## 获准后的固定顺序与停点

| 顺序 | 任务与停点 |
| --- | --- |
| 1. 七个接口 | 规划、起草、核查、修订、纠错载荷、动态调查选择、负责人，各一个中性代表请求。任一失败保留并停止；接口完成不证明业务能力。 |
| 2. 独立资格 | 正常 S1/S2 案例执行规划→两条款起草→隔离上下文 critic→修订，共五个普通请求。冻结候选后暂停，host 通过 `review` 交接两份真实独立评审。原两名评审各至多一次定向复审；未决项不清零、不换人挑 PASS。 |
| 3. 完整八条款 | 资格准入通过后，`run` 从空状态建立完整 run：规划→八次分条起草→critic→修订，共 11 个普通请求。不导入资格或历史候选。完整候选暂停等待独立需求审查，通过后才继续。 |
| 4. 同 run 调查 | 模型选择发现、查询、关系检查、必要澄清及需求修订；程序执行与留证。需求有实质变更立即使旧审查失效并重新暂停审查；不另开 run 绕过失败。 |
| 5. 可选受阻审查 | 存在未解决项时，host 交接独立恢复评审，区分真实数据受阻与缺验收程序；确认不影响拟修复需求及依赖。BLOCKED 必须有证据，缺检查只能 UNVERIFIED/INCOMPLETE；不能把主编码修复移出。 |
| 6. 批准与验收 | 受约束模拟负责人只按既有资料批准限定方案。随后暂停做独立条件—检查覆盖审查；通过后 Harness 在同 run 执行真实 Docker 编码关联修复、容器外实际产物前后验收和报告。负责人批准、评审意见及数据验收分别留证。 |

接口与资格是各自的有限运行单元；**完整八条款开始后的需求审查、调查、恢复、批准、修复和验收必须沿同一 run 恢复**。`review` 有 `qualification/requirements/recovery/acceptance` 四类，仅由 host 在实际观察外部任务完成后登记原报告，不能用作者或模型自行生成的 PASS 代替。`export-stages` 导出规划、初稿、critic、修订及最终字段供开发侧定位信息丢失，不把诊断或评分答案返回业务模型。

## 职责、上限与交付

模型负责需求、关系、调查选择和修复提案；程序负责顺序、版本、权限、累计预算、有限纠错、执行与实际数据验收；真实负责人批准恢复付费及阶段验收，独立评审判断语义和检查覆盖。当前 N 分步流程继续复用，不新增模型、工具、调用轮次或编排框架。

全阶段最多 **51 个新增请求、444 个累计请求、人民币 ¥40**，历史消耗及两个 UNKNOWN 预留不重置。资格和完整 run 各至多一次 ADA 合同纠错；完整 run 为 11＋26 个普通请求及共享一次纠错，负责人最多 4 次计入后 26 次，工具帽 40。负责人合同失败即停；新 UNKNOWN、来源/权限变化、语义关键缺口、容量或预算不足均停受影响路径，余额不授权重跑。

交付逐项 GA-AC-01～10 证据、完整需求与未评估范围、同版主编码修复 FIXED 的实际产物证据、真实受阻及未验证项、累计费用和专门 Review。允许有依据的混合终态，不要求全数据 READY；缺程序验收不能冒充业务 BLOCKED。程序通过、模型质量、实际数据结果分开报告，不合并 PR、不关闭 Issue、不启动 Gate B/C。

现有[304 项入口相关测试收据](reports/gate_a_priority_entry_tests.json)仅支持软件接线；其中模型、评审与沙盒为替身，不证明真实模型、该入口真实 Docker 或业务验收通过。主实现者随后完成[真实环境零 API 前检](reports/gate_a_priority_actual_preflight.json)，修复命令成功却错误退出的问题，并通过[110 项受影响回归](reports/gate_a_priority_cli_exit_regression.json)。`prepare/preflight` 退出 0 只表示命令完成；是否准入必须读取 JSON 阻塞项，当前仍未准入。本页不是专门代码审查或业务验收。

恢复授权之前的[完整材料只读前检](reports/gate_a_priority_final_materials_preflight.json)已通过实际CLI检查，唯一阻塞为付费窗口未授权。资格/八条款首请求为13,740/12,569保守token；只证明首请求容量。后续[有限恢复申请](GATE_A_PRIORITY_EXECUTION_APPROVAL.md)必须由负责人明确批准后才能激活，不因本页记录准备完成而启动。
