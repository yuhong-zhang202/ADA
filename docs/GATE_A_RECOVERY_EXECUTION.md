# Gate A 恢复执行记录

2026-10-24。进度75%，不是验收通过率。基线main仍为0ce33b22bfb4355b7165cf5761702ede9b3b3ff7；本分支从PR #35的ea70135开始，PR #31/#34/#35依赖未合并。负责人明确确认恢复建议；[授权与固定窗口](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6383389818)。

## 唯一真实窗口的最终结果

**run33未通过，Gate A仍75%。** 运行提交4f574b5（代码d2f338f），实际模型qwen3.8-max-0902。合法复用run24候选后，程序重验7个源查询；模型8次条款复核、1次完整深验修订、5次关联调查，共14次付费调用，全部SETTLED，21个工具动作均经门控执行。没有合同错误，但停在ADA子上限14；总上限16中预留给负责人的2次未用。没有align_plan、批准、沙盒或正式验收。实现负责人承担14/2窗口分配未能支撑本次调查闭合的责任；不是密钥、Docker或余额阻断，也不能据此证明放宽次数就会成功。

负责人另行明确批准业务内容外发后，独立任务01a16db4-e74a-7822-89ec-fa6824f7ff9a读取精确最终34需求、说明书和固定正常模拟规则，不含源行/评估答案/密钥，返回NOT_MET（5 P1/7 P2）。原样结果及输入hash已保存；不回写模型需求，不登记正式PASS/受阻许可。主要缺口是有效权威身份、原批次保留、未知与否定状态、切片时点、整单数量支撑和发运窗口；还存在无依据硬约束及把目标实现结果当必备输入。F09保留为验收边界问题，不能扩大解读为禁止检查既有接口；F12仅说明权限依据混用，未发生实际越权。

原账本33run/330请求，328SETTLED估算¥19.389906，加2笔原UNKNOWN完整预留¥0.303264，占用¥19.693170/¥22，剩余¥2.306830。本轮¥3.309552，无新增UNKNOWN/PENDING；费用为程序估算和预留，不是平台账单。源manifest及其所有文件哈希复查不变。详见[run33可核对收据](reports/gate_a_run33.json)、[最终需求](reports/gate_a_run33_requirements.json)、[独立诊断原文](reports/gate_a_run33_independent_diagnostic.json)。

**明确结论：恢复工程已实现并审查，本次真实闭环失败；Gate A未完成。** 模型自评与格式/引用合法不足以保证语义完整；本轮也未触发新恢复路径。历史run16或脚本Docker产物不能替代本轮同版验收。此结果只适用于本次模型/配置/工作流/窗口，不能推断Max永远无法完成。

建议后续先提出一个具体、可检验的通用语义改进假设，以及能覆盖调查、澄清、对齐、修复、验收的端到端次数预算；保留明确阶段检查点，避免再把大量额度用于重复自评。改进不能向模型输入本案例独立诊断答案或人工补写最终需求冒充自主推导。若批准新窗口，仍沿原¥22总账，先评估剩余¥2.306830能否支持有意义验证；当前不启动新窗口、不把未用owner槽位改为ADA、不复活终态、不降低验收标准。下面预检和操作说明属于运行前快照，不是再次运行授权。

## 已实现的边界

模型提议带非空unresolved的方案时，保留精确方案、全部需求和证据，在调用负责人和Docker前暂停为WAITING_INDEPENDENT_RECOVERY_REVIEW。外部审查任务对定义完整性、每项未决事实依据、替代调查和指定修复不受影响给出报告；Host绑定任务、源/规则/需求/方案/证据哈希并登记。模型没有登记工具。哈希验证一致性，不证明语义真或防御已被攻陷的Host。

BLOCKED必须引用实际获准工具执行的观察，原因仅数据/访问/系统受阻，且独立审查确认替代路径已用尽；漏查、模型错误不能转成BLOCKED。没有验证器为UNVERIFIED；待查为INVESTIGATING。DEFERRED另须Host核实具体人类决定，绑定需求版本、理由、来源/正文哈希，不从Gate A移除。检查修复的传递依赖，拒绝受未决项影响的修复。独立审查NOT_MET保留，禁止继续批准。

clarify_rules走同一预算模型入口与负责人次数上限，只返回现有规则原文与文档ID，丢弃生成解释；unknown允许无引用，澄清不能批准沙盒。方案审批仍绑定完整版本。局部修复还要经过原独立验收覆盖登记；被选修复的每个条件都必须有检查。容器外检查实际产物；被保留的未决需求永远不因23项数据检查通过而获PASS/FIXED，仍在深验范围内。局部成功停止原因PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED，整体INCOMPLETE。

## 验证与限制

新增恢复安全回归32项，预算回归10项。第一轮完整测试1142通过/4失败：4项均为旧v14合同版本断言；新增clarify工具将合同升级v15后已同步精确版本断言，未放宽行为校验。之后76项相关测试通过。第二次完整回归1138通过/6失败/10错误：向架构文档追加恢复说明触发了旧知识素材的来源哈希保护。已将恢复说明保留在本执行记录与ADR补充，不修改被固定的原架构文件或旧知识素材；未替换旧实验授权/来源哈希。随后完整回归1153通过/1失败（77.68秒）；剩余为本次ADR补充标题被当成重复编号，已修正标题并单独复测，未改测试标准。新CLI原账本读取另补8项通过，预检成功（7源查询、34候选、47208字节）。专门审查发现1项P1/3项P2，已修复并通过205项受影响测试（9.34秒），限定复审已完成，无可操作P1/P2发现；详见[审查记录](reports/gate_a_recovery_code_review.json)。澄清提示另修复旧approve与新clarified的冲突，并保留unknown可无引用。

[真实Docker软件集成收据](reports/gate_a_recovery_docker.json)：一个容器生成真实view.tsv，容器外23项检查通过，来源未改、记录守恒；测试R1为FIXED、R3保留BLOCKED、R2未评估，整体INCOMPLETE。模型/负责人/独立语义审查为显式脚本替身，业务API0，不证明真实模型需求质量或Gate A通过。原始本机收据/tmp/ada-recovery-docker-jglmfsx6/receipt.json；仓库摘要保留产物hash及完整检查。

最终稳定代码d2f338f完整回归 **1162通过、0失败（80.19秒）**；真实Docker集成与预检再跑通过，见[最终离线验证](reports/gate_a_recovery_validation.json)。审查、软件测试不等于真实模型验收。

## 有限真实窗口与零API核查

v26最多1新run/16总请求，ADA≤14、负责人≤2、格式纠正≤1共享16，传输重试0、最多1沙盒。固定qwen3.8-max-0902，原北京端点，61440输入token/60000字节、8192输出、2048思考、180秒。按[官方定价](https://help.aliyun.com/zh/model-studio/model-pricing)2026-10-24核查的输入12元/百万token、输出36元/百万token估算，输出另预留10token，单次完整预留1.032552元。

原账本32run/316请求，已结算估算16.080354元＋两笔原UNKNOWN全额预留0.303264元，占用16.383618元/22元，剩余5.616382元，无PENDING。v26从精确旧计划和用量迁移，不允许空账本；新增UNKNOWN立即阻断。16是次数上限，不是保证能付16次；每次余额不够完整预留即停止。该段为运行前快照；随后迁移并执行run33，最新用量与结论见上文。

从零起草的既有正式路线仅分析＋8草案＋8复核就至少17次，不能装进16。实际只读核验发现run24已有34项候选可通过现有candidate-seed-v1；7项源查询通过当前门控重验，8条款重新复核，不继承批准/自评/验收。run28仍被nested_import拒绝。沿合法run24候选可省去起草，后续动作由模型按证据选择，16次和余额仍不保证完成。不能据此跳过语义审查。

## 操作

在已提交且干净的本分支运行，环境指向既有environment-v4，parent-runs指原run24所在runs，runs指定新受控目录。以下变量仅为操作说明，不能拿自造环境替代已批准hash。

```sh
PYTHONPATH=src python -m ada.cli gate-a recovery-run \
  --environment "$ADA_ENV" --parent-runs "$ADA_PARENT_RUNS" --runs "$ADA_RECOVERY_RUNS"
```

默认只重验源、生成首请求投影和检查原账本，不读取Key/不调用API。测试和专门Review通过且预检通过后，实际同一shell关闭跟踪、source已批准凭据文件、只检查PRESENT/MISSING，再给上述命令加`--execute --apply-budget`。恢复同一个新run使用`--execute --resume RUN_ID`，不重复apply；旧终态不能改成新窗口。

待审查时，零API Host入口：

```sh
PYTHONPATH=src python -m ada.cli gate-a recovery-review export \
  --environment "$ADA_ENV" --runs "$ADA_RECOVERY_RUNS" --run-id RUN_ID --output NEW_PACKET.json
```

`begin --task-id ID`登记外部独立任务；`complete --task-id ID --report REPORT.json --report-sha256 SHA256`仅在操作者实际观察该任务结束并检查报告后登记。报告合同见state/readiness_recovery.py；不得由ADA调用或自行编造独立结论。若涉及暂缓，`authorize-deferral --owner-authorization AUTH.json`必须有具体人类决定，文件/URL/hash本身不是授权。知识增强run的所有操作必须显式提供当前corpus/grants/enterprise，任何授权变化拒绝旧证据导出。随后仍要走原`gate-a review`独立验收覆盖入口。

GA-AC-03完整语义、GA-AC-06/07/08同版真实修复与验收、GA-AC-10恢复代码审查已闭合、阶段交付验收仍未闭合；其余证据沿[进度矩阵](reports/gate_a_progress_audit.json)。本文件不降低任何条件，不宣布阶段完成、不合并/关闭任务、不启动Gate B/C。
