# C4：五条主要工作流路径走查（设计证据，非端到端运行）

基线：`origin/main` `138e6999269303ca95df65b8730d227e48fa8729`；范围按 [Issue #5 的 2026-10-12 修订](https://github.com/yuhong-zhang202/ADA/issues/5)。依据为 `PRODUCT_SCOPE.md` §3–9、`ARCHITECTURE.md` §2–9、ADR-018～034 与已合并 B 源码。状态“已实现”仅指所述窄子路径，不能扩展为完整 ADA。

| 路径与入口 | 当前职责、建议与程序 Gate | 保存、人工停止与最终验收 | 本轮状态及实质缺口 |
| --- | --- | --- | --- |
| 1. 数据本来满足：已批准的 Source、显式 Requirement/criterion，schema/profile 等只读证据充分 | B `context.build`/模型提出 Action；`policies.gate` 对工具、参数、Source、Evidence ID 和工具预算校验；`ReadOnlyTools` 执行 | `RunStore` 记动作、Gate、执行、Evidence；`validation.conditions` 独立检查指定条件；报告仅说该 Requirement 的条件结果 | **窄路径已实现并由 B 验证**。完整需求提取、跨源发现、部署级 Readiness 与全生命周期迁移未实现；不能把 B 的 PASS 当产品验收 |
| 2. 需获准沙盒准备／修复：Evidence 指向可修问题，关键语义／权限／计划已批准 | 模型只提 Proposal；计划中的 Repair Gate 必须验证 Evidence、操作类型、输入版本、参数、批准、预算；C2 `SandboxRunner` 仅提供合成数据的隔离执行边界 | 每尝试独立输出；C2 外部 `validate_synthetic_artifact` 验证明确版本的产物；未来应把 Before/After、失败半成品与 Requirement Acceptance 持久关联 | **C2 隔离原语已实测，业务路径仅设计**。Repair Gate、真实数据准备、Before/After 和完整外部 Acceptance 仍是产品 Gate A 的单独实现；本轮不得连接生产写入 |
| 3. 等待人工语义／权限确认：现有调查不能可靠决定业务语义或当前批准不足 | 产品的集中 HITL 与授权人身份校验仍待实现；C1 的合成回答由新进程恢复，恢复前程序重检当前权限、批准、输入／需求版本、配置及累计调用预算，模型只提出合成 Action | `RunStore` 保存问题、Evidence、回答、意图与产物验证；C1 对重复执行编号不重做副作用，缺产物则停为 UNCERTAIN；收据验证后回到 INVESTIGATING，Requirement 不签 PASS | **C1 限定机制已实测，完整 HITL 仅设计**。当前 C1 gate 的 permission/approval 为调用方提供的受控布尔输入；真实授权人身份、批准记录、作用域和动态失效逻辑尚未接入，不能视为生产授权验证 |
| 4. 证明确实缺数据／无法满足：获准调查及替代路径核查后形成有依据的 Blocker | 模型可提出缺口／停止建议；程序需核查引用、调查充分性及停止原因；业务权威性仍归 Human | B 对明确不满足会留 `open_issue`、Evidence 与条件结果；最终 Remaining Blockers 和真正的 Readiness 报告应由独立规则汇总 | **B 有局部记录，完整路径仅设计**。B 的 `NOT_SATISFIED` 不等于已穷尽替代数据或准许关闭 Requirement；需要独立的停止判定与最终 Outcome 映射 |
| 5. 工具、网络或系统失败：超时、403、连接失败、进程中断或不一致产物 | B 把 access/timeout/format 分类，不把工具错误直接当数据缺口；C1 对已开始执行却缺可信产物停为 UNCERTAIN，恢复前重检 Gate | B 留错误事件；C1 留执行意图／不确定状态并保留既有 Evidence；人工核查后才可新尝试；外部验收不能读取半成品 | **代表性失败已实测，完整恢复策略仅设计**。只读有限重试、故障分类、全局预算与跨阶段状态迁移仍需产品 Gate A 实现与测试 |

## 交接缺口与去向

1. **正式授权／预算 Gate**：C1 证明恢复时重新检查传入的当前条件，但真实权限、批准身份／作用域和 Run/Requirement/Operation 三层预算账本尚未接入。进入产品端到端前实现为程序服务；模型不得提供这些事实。
2. **Repair Gate 与真实沙盒验收链**：C2 只支持 `synthetic_orders`、固定镜像、固定输出合同。后续产品任务需把已批准输入引用、修复参数、版本、Before/After 和独立 Acceptance 连接起来；本轮不接企业数据。
3. **状态与最终报告**：五路径跨 Requirement 的生命周期／Outcome 映射、集中 HITL、Blocker 判定和最终 Readiness 汇总尚未实现。先细化最小迁移表与交接合同，再做产品 Gate A 的端到端开发。

此走查没有改变 `PRODUCT_SCOPE.md`、ADR、Ground Truth 或历史评估资产，也不宣称 C3 或完整产品已运行。
