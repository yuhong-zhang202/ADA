# 需求关系推导：首次离线实施与历史容量阻断

后续更新：负责人已批准按步骤容量修订，见 [v29 实施与准入记录](GATE_A_RELATION_V29_IMPLEMENTATION.md)。以下保留首次验证的历史状态和失败证据。

2026-10-24。负责人已在本任务确认按修订方案实施，先离线验证/审核，通过后才在累计¥40内开展有限实验。**当前只完成可选关系流程及离线验证；容量准入失败，未迁移预算、未发起业务API。Gate A仍75%（工程估计，未验收）。**

基线：`70496fb7645a8d55b0c73c6ff80760dec8b05afe`，依赖PR #37；本分支`issue30-relation-reasoning-20261024`。本轮认证只读核对远端main仍为`0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`，Issue #30/#32仍OPEN。沿原独立工作树继续，历史分支及实验结论不改。

## 已实现

在原LangGraph的propose/gate/execute/checkpoint链增加可选`relation-reasoning-v1`：操作/关系计划、逐条款起草、隔离上下文的全局核查、一次跨条款修订。S1/S2五步，完整八条款十一步。不是独立编排器或第二个自主Agent。

计划/问题/补丁均为模型候选。程序核验结构、正常条款引文、稳定ID、版本、最终字段映射、补丁原子性及未改项守恒；整项缺失允许无需求引文，但必须引正常说明书。新增需求及原计划漏项可有据补充；修订要求每项问题有处理记录，接受问题但无实际定义变化会被拒绝，仍不代表改动有语义效果。全部最终映射重新绑定当前定义，旧批准/验收清除。未知不会由程序转成数据BLOCKED。

核查上下文白名单排除原计划、自评、历史观察和其他运行产物，保留完整正常规格/规则、同一方法正文和完整候选。必要时对重复字符串做带明确位置表的可逆去重，往返恢复完全相同；不裁剪必要内容。修订计划采用显式upsert，省略项保留，避免要求模型原样重发整份计划。

新模式在末端明确为`RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED`，不执行数据调查或产生PASS/FIXED。原v28账本明确拒绝新模式，不能利用旧对照窗口发新流程请求。由于容量准入失败，新累计预算窗口/正式runner尚未启用或迁移。

## 离线验证

相关新旧工作流、投影、需求trace、候选恢复与旧账本回归：**181 passed**（整组复跑16.95秒）。命令：

```sh
PYTHONPATH=src:. python -m pytest tests/integration/test_relation_reasoning.py tests/integration/test_delivery_comparison.py tests/integration/test_gate_a_route.py tests/unit/test_delivery_comparison_budget.py tests/unit/test_readiness_projection.py tests/unit/test_requirement_trace.py tests/unit/test_readiness_seed.py -q
```

使用既有Python3.12虚拟环境。新测试禁止socket连接，覆盖五步真实图调用、整项漏项新增、伪关闭/悬空/旧版本的原子拒绝、跨条款映射重验、未知/验收边界、工具阶段、撤权、上下文隔离、可逆去重、截断用量保留、每步关闭重开checkpoint和终态不重发。Fake transport只验证机制，绝不作为Plus效果证据。旧流程回归包含直接提供/检索共同输入一致性。另将冻结70496fb版本的真实project函数与当前函数输入同一40条压力上下文，普通请求及格式反馈逐字一致；在提议的新分步骤额度下也保持同一payload并满足10%余量，见[旧流程等价性记录](reports/relation_baseline_equivalence.json)。这只覆盖该夹具，正式新案例仍需准入。

容量脚本`python -m scripts.relation_reasoning_preflight --output <新文件> --historical-checkpoint <只读历史run33检查点>`实际走原图/真实序列化，使用受控本地假响应。全步骤测量在本地可越过尺寸门槛收集后续请求，明确标`continued_for_offline_measurement_only`；同时逐步调用真正的限额投影，记录实际会阻断的位置。没有真实transport或StageLedger写入口，不是在线绕过。输出截断仍按适配器判未完成。

[容量记录](reports/relation_reasoning_capacity.json)包括：小规模S1/S2、40条完整中性需求/32操作/64关系的S1/S2与八条款压力，以及历史run33的34条完整实际需求配合相同中性压力计划。历史模型候选仅为离线容量夹具，未用作新模型种子或评分答案。

| 输入组合 | 图机制完成 | 最大普通请求wire字节 | 最大普通保守token | 含一次格式反馈的最大wire字节 |
| --- | --- | ---: | ---: | ---: |
| S1/S2，8条中性需求 | 是 | 31,577 | 27,991 | 33,707 |
| S1/S2，40条压力需求 | 是 | 145,752 | 124,886 | 185,204 |
| 八条款，40条压力需求 | 是 | 148,796 | 126,586 | 188,248 |
| 八条款，历史34条＋中性压力计划 | 是 | 183,090 | 135,023 | 220,772 |

所有数值均为无损去重后的实际请求序列化。固定上限98,304 wire字节/100,000保守token；10%余量要求分别≤88,473.6字节/90,000 token。**压力组没有通过，即使取消10%余量也有请求超限；不得启动付费校准或正式对照。** 历史34条组合不是历史上真实发送过的请求，是本轮构造并实测的离线压力输入。八条款机制完成不意味着语义完整。

## 费用与剩余工作

只读原账本仍43run/383请求，累计保守占用¥21.748624，余额¥18.251376；2笔历史UNKNOWN预留保留。新增百炼请求0、费用¥0。未加载Key、未发送连通性测试、未修改计价或总账。

预算增量窗口、正式新案例/评分冻结、有限真实试跑与六次对照/四次诊断、双评审和条件性完整说明书验证均**尚未执行**。当前不能说明Plus有效或无效，更不能说明Gate A完成。容量门槛没有通过前，继续搭建付费入口不能解决已知障碍。

已提出并离线模拟[按步骤容量与费用修订](GATE_A_RELATION_CAPACITY_REVISION.md)，新的压力测量保持10%余量，但仍待确认；不自动提高上下文、不裁剪需求、不降低评分、不偷用剩余预算。[专项代码审查](reports/relation_reasoning_code_review.md)已完成：在受审差异与相关源码范围内未发现可确认的实质缺陷；审查者未复跑测试，容量失败仍是阻断。PR保持Draft；不合并、不关闭Issue、不启动Gate B/C。
