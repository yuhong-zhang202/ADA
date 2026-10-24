# v28专项审查与案例复核

代码初审基于66cf458相对3c3e3b8，实际diff及相关源码；案例复核独立读取正常模拟输入和隔离评分表，无正式输出。所有审查均为现有Codex服务，非百炼业务请求。

## 代码初审原文

发现两个可操作问题，涉及重试准入和初始化恢复。已完成12个变更 Python 文件的语法检查、内存账本验证及模拟中断复现，未修改文件或发起网络、付费调用。快照缺少 pytest、LangGraph 和完整案例、方法、评分材料；完整集成测试、真实账本迁移、授权原文及实际输入的答案隔离未验证。

Full review comments:

- [P2] 将试跑重试绑定到已核查的机制修复 — /tmp/ada-delivery-review-20261024/src/ada/state/delivery_comparison_budget.py:96-102
  首次试跑因两次搜索无命中等原因未完成时，这里只检查完成标志、资金和正式运行是否开始；即使 Freeze 完全相同、没有任何机制修复证据，也能注册 calibration-retry 并预留新的付费请求，已通过内存账本复现。这允许把模型失败直接变成重新尝试，不符合[协议第41行](docs/DELIVERY_COMPARISON_PROTOCOL.md#L41)限定的“离线机制修复后重试”。应在注册前核查失败原因及对应修复、离线验证记录，落实费用授权边界（[AGENTS.md:72](AGENTS.md#L72)）。

- [P2] 让运行注册与清单保存之间的中断可以恢复 — /tmp/ada-delivery-review-20261024/scripts/run_delivery_comparison.py:176-176
  如果进程在 register_run 提交后、manifest.json 完整保存前中断，该 unit 已永久注册，但恢复入口依赖的清单不存在或不完整。再次正常执行会因目录已存在失败，--resume 则无法读取清单；即使删除目录，新 run_id 也会被 comparison_unit_already_registered 拒绝。这使尚未发送请求的运行无法通过现有入口继续，模拟初始化中断已复现。应让初始化可幂等恢复，并能从账本找回已注册的 run_id 和清单。

## 案例初审原文

**结论：Blocked，暂不宜冻结案例与评分规则。** 三份案例的 SHA-256 均与 rubric 一致；主要评分要求有正常输入依据，但仍有两处影响一致判分的问题。

1. **V1 的单批完成边界不明确。** 合同允许“最多两批”，因此包含一次发完整单；但又无条件要求“余量必须给出独立的候选发货日期”，评分也要求覆盖该日期。若没有余量，如何判分没有规定，可能把合理的单批方案误判为缺失。应先明确零余量时的适用规则。依据：[V1.json](/tmp/ada-delivery-case-review-20261024/V1.json:1) 的 `rules.facts[RULE-CONTRACT]`；[rubric.json](/tmp/ada-delivery-case-review-20261024/rubric.json:1) 的 `case_extensions.V1.K09`、`common_criteria[K09].equivalence`。

2. **总分聚合规则尚不完整。** D/V1 各有 10 项，V2 增加 K11 后有 11 项。协议明确案例等权、V1 重复先平均，但没有明确案例内如何归一化，以及 `unresolved=null`、未完成运行的空分数如何进入汇总。直接平均案例原始总分会使 V2 权重偏高；需要冻结可复现的计算规则。依据：[protocol.md](/tmp/ada-delivery-case-review-20261024/protocol.md:25)；[rubric.json](/tmp/ada-delivery-case-review-20261024/rubric.json:1) 的 `case_extensions.V2.K11`、`judgment`。

其余检查未发现明确的实质矛盾：V2 的调拨仅在使用异仓供给时适用，单位换算也明确豁免同单位记录；评分接受可信的等价表达，没有强制固定字段或独立质检表。

本结论仅针对指定文件的案例与评分就绪性。尚无模型产物，不能判断实际质量或 B/C 优劣；未核查目录外的授权、价格或运行记录。未生成示范答案，未修改文件。

## 案例修订复审原文

**两项发现均 Closed；未发现新的实质阻塞。就本次复核范围，案例与评分规则已具备冻结条件，但不代表实验可以立即启动。**

1. **Closed — V1 单批完成边界。** 合同已明确允许一批发完整单，只有正余量才要求独立候选日期；S1、K09 和协议描述一致。零余量豁免的是第二批日期要求，K09 本身仍参与评分，不改变 V1 的10项分母。依据：[V1.json 的 S1、RULE-CONTRACT](/tmp/ada-delivery-case-review-v2-20261024/V1.json:1)、[rubric.json 的 K09 及 V1 扩展](/tmp/ada-delivery-case-review-v2-20261024/rubric.json:1)、[协议第17行](/tmp/ada-delivery-case-review-v2-20261024/protocol.md:17)。

2. **Closed — 总分聚合规则。** 现在明确：完整／部分／缺失取1／0.5／0，D/V1除以10、V2除以11；未完成或存在未决项则该次为null。V1两次均非null才平均，三个案例均非null才计算组等权均值；不得补零或仅平均成功结果，完成率仍以每组4次为分母。rubric与协议一致，描述性分数也与达标条件明确分开。依据：[rubric.json 的 judgment](/tmp/ada-delivery-case-review-v2-20261024/rubric.json:1)、[协议第19行](/tmp/ada-delivery-case-review-v2-20261024/protocol.md:19)、[第25行](/tmp/ada-delivery-case-review-v2-20261024/protocol.md:25)。

受影响的一致性检查通过：实算 D、V1、V2 文件 SHA-256 均与 rubric 登记相符，评分项数确为10／10／11；V2的条件性调拨、同单位免换算规则仍与评分一致。依据：[V2.json](/tmp/ada-delivery-case-review-v2-20261024/V2.json:1)、[rubric.json](/tmp/ada-delivery-case-review-v2-20261024/rubric.json:1)。

**就绪范围仅限案例与评分文本。** 没有实际实验输出，不能判断模型质量、B/C优劣或Gate A达标；目录内也不足以核实账本迁移、安全加载及同Freeze试跑等启动条件。[协议第47行](/tmp/ada-delivery-case-review-v2-20261024/protocol.md:47) 本次只读取此目录，未修改文件，未生成模型需求或答案。

代码两项P2已修复并补回归，定向复审尚待完成。案例两项已关闭；评分v2在任何真实输出之前冻结。审查不代替实际实验或Gate A验收。

## 修复定向复审原文

受审提交a781b07。

两项原 P2 均 closed：重试默认拒绝，启用须绑定原失败收据、旧 Freeze 和专项修复审查；缺失或截断的 manifest 可从账本恢复并保留截断原件。聚合器仅汇总外部评分，正确执行归一化、案例等权和 null 传播，不判断业务语义；未发现新增可操作回归。已独立执行聚合检查及模拟账本／文件系统分支验证，未重跑所述17项测试或完整集成，未发起网络或付费请求。

## 唯一次校准修复审查

受审3859404相对a781b07，诊断/测试/审查原文分别见delivery_calibration_diagnosis.json、delivery_calibration_repair_tests.txt、delivery_calibration_repair_review.txt。审查支持通用索引机制缺陷分类，host核对实际失败收据和原账本后绑定记录；非模型自行授权，未修改业务提示、方法或评分。

## 评估侧匿名导出初审

受审0c49e1a；以下问题限于评分材料导出，不改变业务运行代码、提示、方法、案例或评分表。五项相关测试已验证修复，定向复审待完成。

内存复现确认了上述三个问题；聚合器的权重、完整分母和 null 传播检查通过，未发现自动评定业务语义的问题。环境缺少 pytest，未复跑所称四项测试；包内无真实输出，也无法核实双评审隔离、不同洗牌及轨迹延后开放。未修改文件，未调用网络或模型。

Full review comments:

- [P1] 校验嵌套字段，防止首轮盲评泄露分组和轨迹 — /tmp/ada-delivery-export-review-20261024/eval/delivery_comparison_export.py:44-46
  当 requirements 或 analysis_items 内含 arm、run_id、cost 或 trace 元数据时，这些字段会被原样导出；内存复现已确认嵌套 trace 中的分组、费用和运行编号全部保留。现有测试只覆盖顶层秘密字段，不能证明盲评包安全。应按业务字段白名单校验或投影嵌套对象，并检查直接复制的 normal_input 和 rubric，满足 [CONTRACT.txt:1](CONTRACT.txt#L1) 的首轮隐藏要求。

- [P1] 将共同冻结版本绑定到终态回执或独立可信摘要 — /tmp/ada-delivery-export-review-20261024/eval/delivery_comparison_export.py:27-30
  当前仅验证 manifest 与当前 freeze 相互一致，没有将冻结摘要绑定到已核验的终态回执。内存复现中，替换 rubric 并同步更新 freeze 和各 manifest 后，无需修改任何 result 或账本回执，导出仍成功；因此只能证明文件当前自洽，不能证明评分规则是运行时冻结的版本。应从可信回执、账本或独立固定摘要核对冻结版本，以满足 [CONTRACT.txt:1](CONTRACT.txt#L1) 的冻结与哈希绑定要求。

- [P2] 在转换或判断 complete 前强制检查布尔类型 — /tmp/ada-delivery-export-review-20261024/eval/delivery_comparison_export.py:29-29
  若回执中的 complete 是字符串 "0"，且账本 complete 为 0、摘要匹配，int() 校验会通过，但后续真值判断会将它视为已完成，导出 requirements 并设置 incomplete_not_semantically_scored=false。内存复现确认了这一矛盾，也违反了 [CONTRACT.txt:1](CONTRACT.txt#L1) 的 complete bool 要求。应像 aggregator 一样先要求 type(complete) is bool，再进行回执比较和输出分支判断。

## 匿名导出修复复审与闭环

首轮复审（d6f8195）原文：

原第二项（可信账本绑定冻结版本）和第三项（转换前检查布尔类型）关闭；第一项的候选嵌套字段已修复，但 normal/rubric 过滤仍开放，另发现未完成运行导出回归。结论来自实际代码检查和内存合成复现；环境缺少 pytest，未独立复跑所称五项测试。未提供真实输出或答案，因此不确认实际内容无泄露、双评审隔离或轨迹延后开放。

Full review comments:

- [P1] 补齐 normal 和 rubric 中的执行顺序过滤 — /tmp/ada-delivery-export-rereview-20261024/eval/delivery_comparison_export.py:29-30
  若 normal_input 或保留的 rubric 子树包含执行顺序字段 `sequence`，当前黑名单不会拒绝它，后续仍会原样导出；这里并不是完整的结构白名单。内存复现确认：哈希和可信账本校验均通过时，normal 中的 `sequence` 仍进入盲评包。因此原第一项仅部分关闭，应补齐执行元数据检查，满足 [CONTRACT.txt:1](CONTRACT.txt#L1) 明确要求隐藏 sequence 的约束。

- [P2] 不要用完整候选结构阻断未完成运行的导出 — /tmp/ada-delivery-export-rereview-20261024/eval/delivery_comparison_export.py:66-66
  当已核验回执的 `complete=false`，且候选字段缺失或仅有部分结构时，新增的无条件校验会使整个八样本导出失败，尽管这些字段随后本应被替换为 `[]`。内存对比确认：同一未完成回执在旧版正常保留，新版抛出 `KeyError` 或 `ValueError`。应只对实际导出的候选内容执行完整结构校验，同时保留所有回执检查，以遵守 [CONTRACT.txt:1](CONTRACT.txt#L1) 的未完成运行也必须保留要求。

最终定向复审（21b1874）原文：

对照 repair.diff 和当前源码，两项遗留问题均已关闭：normal 与投影后的 rubric 限制字段及嵌套结构，并拒绝 sequence；未完成回执导出空候选，不访问或校验缺失的候选字段。可信账本冻结绑定和严格布尔检查保留，限定范围内未发现具体回归。环境缺少 pytest，未独立复跑六项测试；本结论不包含真实答案或语义评分验证。

全部可操作意见已修复并定向复审关闭；最终六项导出/汇总测试通过，并核对真实冻结正常输入、评分表和开发试跑候选结构可被白名单接受。未读取正式评分，也未改业务模型冻结代码。

## 真实实验的双盲评与轨迹复核（2026-10-24）

8次正式运行已全部取得终态后，评分侧验证原账本回执、冻结版本及正常案例，再生成不同洗牌的alpha/beta匿名包。两份独立初评均完成并封存后才交付各自的脱敏轨迹；本轮实际产物、评分及该Codex目的地的补充授权由负责人明确批准。没有追加百炼调用，也没有修改正式业务模型产物。

两份轨迹复核完成，原盲评SHA未变。16份初评、16份轨迹后评分的结构、完成状态、标准项集合和最终需求逐字引文均经宿主核对；另332处轨迹JSON指针与原件一致。上述程序检查不建立语义正确性。全部实际记录见[评估目录](delivery_comparison_evaluation/README.md)及[最终轻量检查](delivery_comparison_final_checks.json)。

原文对照后保留15项评分分歧及6条错误观察的解释分歧，未降低标准或改评估答案。全部六份完成产物均有双方认同的关键缺口；两份未完成不评分。双评审没有产生质量PASS，不代表Gate A验收。运行代码在正式冻结后没有变更，本次尾部提交只有实际结果、失败原文、审查证据和交接文档，不重复进行无关代码风格审查。
