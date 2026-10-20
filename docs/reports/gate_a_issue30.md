# Gate A / Issue #30：部分实现与阻断报告

2026-10-20；作者自检，不代表 Gate A 验收。授权 [Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30)。独立分支 `issue30-gate-a-20261020`，基线 `0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`。未合并、未关闭 Issue、未进入 Gate B/C。

## 当前结论

**Gate A 尚未完成。** 首次正式请求在 30 秒后超时，模型未返回需求草案／usage。程序将请求记为 UNKNOWN，并保留 ¥0.114768 最坏预留；不是已确认扣费。共享 ¥10 预算没有重置，尚无第二次付费请求。需负责人提供百炼同一北京业务空间该条请求的实际状态、输入／输出 token 与费用记录，才能核清计费。不能用估算替代平台证据、直接清空总账或盲目重试。

真实请求 ID `1d777451f3774261a53707a6ef0511d8:ada:0`；固定模型 `qwen3.7-plus-2026-05-26`；2026-10-20 16:57:42～16:58:13 UTC（柏林18:57:42～18:58:13），运行代码 `4c4ec5228f4e42856fc067ffe2564667c2691de8`。无完整需求、无自主调查轨迹、无正式修复和 Acceptance。原失败及 manifest 保留，见 [失败收据](gate_a_run1_blocked.json)。

## 逐项对照（保留原条件）

### GA-AC-01 基线/范围

原条件：已合并 A/B/C 基础被复用；主场景为制造业目标 Agent 数据就绪性，不是订单业务分析、目标 Agent 开发或电商主线；新旧数据路线/状态文档一致、历史结果保留。

**满足（范围自检）。** 采用 main 0ce33b22bfb4355b7165cf5761702ede9b3b3ff7；保留旧 C 入口／历史记录，扩展 LangGraph、SQLite、Adapter、Sandbox；制造路线写入产品基线说明、架构、ADR-035、当前阶段。

证据：PRODUCT_SCOPE.md；docs/ARCHITECTURE.md；docs/DECISIONS.md；旧 C 回归。

### GA-AC-02 架构硬门槛

原条件：实际 CLI 启动既有 Harness/Workflow；完整轨迹显示 LLM 建议经 Workflow/Policy Gate 才调用工具，正式状态和独立验收由程序掌握。不存在直调 Qwen 判 PASS、调用旁路、case_id 固定调查路线或 Mock 冒充。代码接口保持供应商可替换。

**部分实现，完整真实轨迹未验证。** CLI 确实进入既有 Workflow，第一条 ADA 提议请求超时。离线轨迹证明提议→Gate→工具→验收；不能替代真实完整轨迹。无模型 PASS 入口或 case_id 分支。

证据：src/ada/agent/readiness.py；tests/integration/test_gate_a_route.py；gate_a_run1_blocked.json。

### GA-AC-03 完整需求推导＋覆盖

原条件：从目标说明书形成可追溯/有版本的需求草案，对完整能力有覆盖检查；发货判断深入验证，其余清楚标未评估/未验证，不把样本成功宣称全 Agent Ready。

**受阻／未验证。** 需求合同、版本、说明书条款引用覆盖已实现；真实模型尚未返回需求草案。条款引用全覆盖不能证明语义需求完整，独立需求质量验收尚未完成。

证据：src/ada/domain/readiness.py；失败运行 requirements=[]。

### GA-AC-04 数据/模拟可复用

原条件：真实候选下载/字段/关联/许可有实际证据；来源/派生/模拟/故障明确区分；制造记录在实体/数量/时间上自洽，故障与 GT 隔离，正常企业规则与工具合同可获准发现。真实素材不足则具体标 PARTIAL，不冒称真实全流程。

**限定素材 PARTIAL。** 下载 3 文件并核对官方长度、哈希和许可；208 产品、122370 订单行、0 无产品引用。保留产品／尺码结构并模拟制造事实；正式清单隔离 GT。缺真实库存、生产、质检、发运资料，不冒称真实全流程。

证据：gate_a_source_inspection.json；testbed/manufacturing/acquire.py、prepare.py。

### GA-AC-05 调查与人工协作

原条件：模型确实依据工具 Observation 更新假设/选择下一调查；来源/原因/未决项有 Evidence；受约束模拟负责人可以澄清但不造事实、不越权、不见测试答案。403、未评估、未完成、数据真缺口分开。

**受阻／未验证。** 动态工具和受约束负责人角色已实现，负责人只接收普通规则、角色和方案摘要；无真实模型调查及负责人调用。替身回归只能证明工具与权限合同，不能证明模型会根据 Observation 自主调整。

证据：src/ada/tools/readiness.py；src/ada/adapters/readiness_model.py；相关离线回归。

### GA-AC-06 安全修复

原条件：主例找到可靠编码关联依据，经批准范围/Repair Gate，在真实受限 Docker 里生成实际映射/视图；源只读，禁止按名称猜映射、合并异规格、偷偷改业务数量/状态/日期。

**工程实测，正式主例受阻。** 真实 Docker 生成视图且只依据权威完整键关联，源只读、原业务字段保留；探针调用方和负责人为替身。正式 LLM 主例尚未到达修复。

证据：gate_a_docker_probe_v2.json；新版本 Docker 证据另列；tests/unit/test_gate_a.py。

### GA-AC-07 独立需求验收

原条件：外部程序对指定版本真实产物检查关联正确性、重复/遗漏、业务字段守恒及源未改，产出修复前后 Acceptance；另有无依据/歧义或错误关联负例证明不误放行。不是仅 `RECEIPT_VERIFIED`，不是 LLM 自签。

**限定切片工程实测。** 容器外实际文件验收修复前失败／修复后 23 检查通过；错误映射、数量修改、丢行、重复、无依据／歧义及跨产品引用负例拒绝。需求语义覆盖不能由这些文件检查代替。

证据：src/ada/tools/validation/readiness.py；Docker 收据；数据负例测试。

### GA-AC-08 实证E2E与报告

原条件：至少一个正式运行真实连接“说明书→需求→发现调查→必要对齐→沙盒→验收→报告”，有 Run/Requirement/证据/动作/Gate/产物/验收版本链及可复现步骤。报告明确可用、修复、受阻、未评估及可靠性限制；单次演示不等于稳定/生产通过。

**不满足／受阻。** 首次真实 run 在第一条提议请求处 timeout_unknown，0 个模型 Proposal、0 次工具；没有完整 E2E。没有用探针或旧 C 收据替代。

证据：gate_a_run1_blocked.json。

### GA-AC-09 安全、恢复与总费用

原条件：合成角色与 ADA 共享 ¥10 阶段总账，受控出站/密钥隔离；相关暂停/恢复、批准变化、预算不足、已结算无重复请求与半成品隔离用实际测试验证。平台账单与程序估算分开，无不明费用/请求漏记。

**部分实测；平台计费待核清。** 角色／运行／工作树共享原子总账，预留及恢复负例通过。第一次请求记 UNKNOWN，预留 ¥0.114768，未重试；实际平台费用未知，禁止新请求。

证据：src/ada/state/stage.py；预算与恢复回归；失败收据。

### GA-AC-10 交付与审查

原条件：可运行 CLI/README、数据获取与环境说明、测试/评估命令、代码/配置版本、脱敏执行报告及验收矩阵、六栏 PR 和最终适用 head 的专门 Review；重要修复带回归，未跑/受阻如实注明。Gate A 自检完成需负责人验收，不能自行宣布阶段或生产部署完成。

**部分完成，专门 Review 待完成。** CLI、数据获取、运行说明、失败收据、验收矩阵与六栏 PR 已准备；适用 head 的专门审查及真实评估重跑尚待完成。

证据：docs/GATE_A.md；本报告；PR 第4／5栏。

## 证据边界与复现

- 真实来源：[Mendeley v1](https://data.mendeley.com/datasets/pf2w725pw3/1)，DOI 10.17632/pf2w725pw3.1，2024-12-24，CC BY 4.0；原 WMS 数据已有匿名化／随机化。此任务只复用身份与尺码结构，业务数量、日期、状态、规则、批准均显式模拟。原始资料仅本地只读，未上传 GitHub 或发送模型。详见 [来源检查](gate_a_source_inspection.json)。
- 费用：固定首轮最多 3 runs、72 calls、每 run 24（含负责人最多2），单调用输入上界24576、输出预留8202 token；传输重试0、格式修复0、每 run 沙盒最多1次。按北京固定模型每百万输入 ¥2／输出 ¥8，72次最大预留 ¥8.263296；总额仍被 ¥10 硬限制。价格来源：[百炼官方定价](https://help.aliyun.com/zh/model-studio/model-pricing)，核查日2026-10-20；非账单。
- 第一版在提交 `4c4ec5228f4e42856fc067ffe2564667c2691de8` 上相关回归 93 passed。恢复／业务引用修复提交 `8448348332c0efb018c8ff37cb9c7829b41c82aa` 的相关回归 101 passed（107.17秒）。初次追加测试中多进程冷启动超出原10秒测试等待，调整为最多60秒并在失败后终止测试子进程；实际并发原子断言未放宽。后续审查以 PR 最新记录为准。
- Docker probe v2 为 environment-v3，23 checks，before false／after true；实际输出与源哈希由容器外程序检查。**调用方与负责人是确定性替身，模型 API 调用0**，仅证明工程边界，不是自主质量评估。原始实际 TSV／SQLite 仅本地留存；提交收据包含版本／哈希／计数，不包含原始企业数据或密钥。
- 恢复修复保留每版报告，重新检查已完成产物；单 run 持互斥锁，未明沙盒效果不重复。跨产品引用新增负例，环境重新生成，旧环境和失败不修改。
- 命令、必需环境及数据获取见 [运行说明](../GATE_A.md)。测试替身目录只用于软件回归；真实模型质量（完整性、自主选路、澄清可信性、E2E）尚未评估，不能报告质量分数或生产资格。

## 未完成与下一步

原任务内：核清 UNKNOWN 计费；评估是否需调整30秒超时（当前不可变计划不静默修改）；随后在原 ¥10 阶段余额和有限重跑额度内完成真实模型闭环、独立需求质量验收、失败诊断和必要修复；最终 head 专门 Review 与负责人验收。未批准移出任何 GA-AC 条件。预算不足或计费仍不明则保留失败并停止受影响调用。当前即使 PR 工程审查通过，也不能宣称 Gate A 达标。


## 最后一次离线验证

2026-10-20，代码 `8448348332c0efb018c8ff37cb9c7829b41c82aa`、environment-v4：Docker probe v3 的5秒输入准备超时，退出清理还残留一只输出卷；保留[失败记录](gate_a_docker_probe_v3_failure.json)，精确检查该次卷无使用者后移除。相同代码与有限超时的唯一复跑 probe v4 成功，实际视图23项检查通过，源哈希未变，边界断言成功，见[成功记录](gate_a_docker_probe_v4.json)。两次均无模型 API 调用。超时可靠性限制仍保留，不据成功复跑删除失败或宣称稳定。

负责人未能查到平台记录并授权实现方判断是否重试；判断为不重试，遵守冻结计划的未知计费停止规则。该 UNKNOWN 继续保留，不伪造零费用或已结算状态。专门 PR Review 继续，真实模型闭环仍受阻。


## 第一轮专门 Review 与修复

[GitHub Review](https://github.com/yuhong-zhang202/ADA/pull/31#pullrequestreview-5588845907) 审查 `ba51a48`，提出两项 P1。已接受并实施修复：

1. [环境未绑定授权](https://github.com/yuhong-zhang202/ADA/pull/31#discussion_r4327976862)：正式 CLI 在授权／总账注册前核对代码固定的 environment-v4 及说明书、规则、条件哈希；替换后自洽的 manifest 不能取得正式运行资格。旧首请求的授权环境绑定不足属于历史实现缺口，保留其失败收据，不回写成已具备新保护。
2. [UNKNOWN 无可审计核对终态](https://github.com/yuhong-zhang202/ADA/pull/31#discussion_r4327976877)：新增操作员核对入口与 RECONCILED 状态，保留原错误、真实平台导出哈希、人工核对信息及实际用量费用；无响应不能重放，预算仍跨运行累计。当前没有平台证据，因此真实 UNKNOWN 未变。新功能只在隔离测试账本验证。

最终修复提交、回归结果和复审结论见 PR 第4／5栏。上述工程修复没有补足正式模型 E2E，不降低 GA-AC 条件。


第二轮[复审](https://github.com/yuhong-zhang202/ADA/pull/31#pullrequestreview-5588930575) 针对 `ef9f680` 新增 P1：[禁止复用平台证据核对另一请求](https://github.com/yuhong-zhang202/ADA/pull/31#discussion_r4328047568)。已在核对写入的同一 BEGIN IMMEDIATE 事务内拒绝重复 provider/request_id 或单请求导出哈希，新增三种重复证据负例；同一请求的相同记录仍幂等，另一 UNKNOWN 保留且继续阻止新调用。实际总账不变，最终测试／复审记录见 PR。


第三轮[复审](https://github.com/yuhong-zhang202/ADA/pull/31#pullrequestreview-5589010751) 针对 `ac1237d` 提出 P1 [崩溃后 PENDING 恢复](https://github.com/yuhong-zhang202/ADA/pull/31#discussion_r4328108896) 和 P2 [报告临时文件阻断](https://github.com/yuhong-zhang202/ADA/pull/31#discussion_r4328108910)。均接受修复：模型发送全程持阶段排他锁，操作员只在无活动发送者且有协议记录/实际计费证据时核对PENDING，恢复证明入账；报告采用唯一临时文件。真实子进程 `os._exit` 崩溃、活动发送者拒绝核对、遗留临时文件恢复均补回归。旧无锁协议的 PENDING 仍需查证，不猜测安全；真实 UNKNOWN 保留不动。
