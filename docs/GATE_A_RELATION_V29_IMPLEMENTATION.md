# 关系流程容量修订 v29：实施与准入记录

2026-10-24。负责人已批准 [容量修订](GATE_A_RELATION_CAPACITY_REVISION.md)，[Issue 授权记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6387264612)。Gate A 仍为 **75%（工程估计，未验收）**。本记录不声称 Plus 需求推理已改善。

## 实现与边界

新增 `relation_budget.py`，只允许原 v28 总账在精确历史基线上增量迁移：43 runs、383 requests、2,136,700 输入 token、1,135,900 输出 token、累计占用 ¥21.748624；两笔 UNKNOWN 原样保留。禁止新账本初始化 v29。

同位置 O/N 输入上限 20k/100k/120k/100k/160k，由 run id 和连续请求序号决定；唯一初次校准格式纠正使用190k，要求已结算的 invalid_proposal 父请求。配置在投影、验证和预留之前确定；重启和缓存回放复用同一请求身份，不改变额度、不重扣费用。程序验证角色、单元、固定顺序、代码/案例冻结、终态、实际结算费率及累计限额。

正式六次运行和四次诊断未消费的预留受保护，不作为已消费金额重复记账。条件性校准重试要求独立存放的主持侧机制修复证据；条件性八条款要求封存的双评审/争议处理收据、全部指定产物绑定以及未来 ¥11.338592 缓冲。业务模型和 CLI 无权授予这两项准入。记录评审收据不表示程序能证明语义判断正确，仍需原文审核。

新增实际 runner `scripts/run_relation_comparison.py`：冻结流程在前，准备案例/评分哈希在后；评分正文不进入运行目录。正常候选沿既有图和检查点运行；诊断候选明确标为外部提供，仅作一次隔离核查，不能称为 ADA 自主产物。保存起草与最终产物供匿名评分。所有真实调用前检查原 Issue 授权、正常输入/方法资料权限与版本；运行时也保留10%容量余量，超限作为未完成保存。

## 离线验证

本次相关回归 **197 passed（21.53秒）**：

```sh
PYTHONPATH=src:. python -m pytest tests/unit/test_relation_budget.py tests/integration/test_relation_runner.py tests/integration/test_relation_reasoning.py tests/integration/test_delivery_comparison.py tests/integration/test_gate_a_route.py tests/unit/test_delivery_comparison_budget.py tests/unit/test_readiness_projection.py tests/unit/test_requirement_trace.py tests/unit/test_readiness_seed.py -q
```

新增测试使用合成历史总账及禁止网络的假传输；覆盖精确分步计费、父请求纠正、错序/重复/未授权配置拒绝、UNKNOWN、未来资金保护、恢复与不重发、冻结变更、双方真实图压力、四诊断、条件性准入和发送锁。测试没有改原总账或加载密钥。

[新配置实际容量测量](reports/relation_v29_runtime_capacity.json)：小规模、40条 S1/S2、40条八条款、历史34条八条款加中性压力计划，全部完成实际图，并在普通请求及格式反馈保留至少10%余量。历史候选仅用于本地容量验证。此前98 KB失败记录保留在[原报告](GATE_A_RELATION_REASONING_IMPLEMENTATION.md)，不得抹除。新 U1/U2 和诊断正常输入尚须容量准入。

## 当前尚未完成

首轮专项代码审查发现两项实质问题，均已修复并补回归；40项受影响测试通过（6.95秒），定向复审已关闭两项问题，未发现新实质回归。另补非制造诊断通用标题/版本，11项runner测试通过，该小改动已通过定向静态核查，审查限制保留。官方计价核对及原总账增量迁移已完成，历史逐行不变。两次真实校准均未完成：首次正常规则引用合同问题已修复，重跑第一步通过、第二步因需求引用范围错误停止。累计新增3请求、结算估算¥0.113532；当前占用¥21.862156，旧UNKNOWN保留。正式对照0/6、诊断0/4、完整八条款0/1，语义结论为证据不足。后续结构约束补全53项测试通过，专项审查问题已关闭，但未经过新的真实校准。[一次恢复建议](GATE_A_RELATION_SCHEMA_RECOVERY.md)待负责人确认，不能复用已耗尽的唯一重跑授权。条件性八条款不是完整Gate A数据调查与沙盒验收，不继承实验评分为PASS/FIXED。


## 审查修复

针对133690a的独立代码审核复现两项问题：诊断输出缺必需字段导致 KeyError 且未封存失败；第三步检查点后中断可能漏初稿导出。现增加诊断完整原生合同校验，使错误作为已结算未完成结果保存；在恢复和每步结束时按已完成条款导出初稿，使用原子落盘并在终态收据绑定哈希。O/N均有第三步中断回归。另将付费入口绑定原总账的真实路径，拒绝复制历史总账另开余额。

可复现离线压力检查（不会读取凭据、原总账或发送API）：

```sh
PYTHONPATH=src:. python -m scripts.relation_reasoning_preflight --approved-v29 --historical-checkpoint <只读历史34条检查点> --output <不存在的新报告文件>
```

[官方价格与输出预留核对](reports/relation_v29_price_verification.json)已于2026-10-24完成：固定Plus快照北京输入¥2/百万、输出¥8/百万；max_completion_tokens包含思考，预留额外10 token。不使用缓存/赠金假设。


最新两次失败及费用见[真实校准记录](GATE_A_RELATION_CALIBRATION.md)，离线补全与待决恢复见[恢复建议](GATE_A_RELATION_SCHEMA_RECOVERY.md)。失败原产物、旧版本及两批退役案例均保留，不混用正式结果。

最新已批准的一次schema恢复也在首步未完成：原文省略引用及显式条款覆盖问题；不是容量超限。窗口已停止，详见[恢复结果](GATE_A_RELATION_SCHEMA_RECOVERY.md#已执行结果与明确停止)。累计占用¥21.899892，正式对照仍0/6。
