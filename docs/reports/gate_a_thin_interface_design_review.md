# 简化接口方案：独立审核与离线核查记录

2026-10-24。对象：[方案v1](../GATE_A_THIN_INTERFACE_OFFLINE_PLAN.md)、[预算脚本](../audits/gate_a_interface_budget_audit.py)、[预算报告](gate_a_interface_budget_audit.json)，产品代码基线`f98017c4f449c0690c409c98ef5f8394f63bc120`。仅方案和审计材料，无src/runtime/生产配置/原账本变更，无新百炼调用。

## 结论

两位与作者分离的Codex审核者分别完成合同/工作流审核与预算/范围审核，并对修改做定向复审。方式为本任务下独立上下文子代理，读取实际文件；这是**独立设计/离线审计**，不是GitHub专门代码Review、业务需求双盲验收或负责人验收。没有调用额外百炼API；不将Codex资源称为零资源成本。

审核任务标识：`/root/offline_contract_review`与`/root/offline_budget_review`；原始意见在本会话的对应子任务返回记录中，本文件保存可核查的范围、发现、处理和结论。定稿方案SHA256为`fffbac9c0e1ade31185222821740cbe8e7dfaa84e3d4b48e342f3e5cb796ed50`。该摘要不是签名或运行批准。

- 合同审核：设计有条件通过，可作为离线实现候选；真实供应商兼容性、新纠错机制与同run闭环尚未实现/验证。
- 预算审核：算术与范围表述通过；当前完整路线不能在¥40下全额预留，付费启动NO-GO。列示费用是受假设约束的情景，不是充分报价。
- Gate A保持75%工程估计，未验收；没有用方案、旧测试、结构通过或AI一致性升级业务状态。

## 发现与处理

| 独立发现 | 处理/证据 | 状态 |
| --- | --- | --- |
| 现有format修复不得修改parameters，不能实现定向字段纠错；host遇首错即停 | 方案§3单列提交前分层收集、错误掩码、拒绝事件、一次原子槽位、全量重验；不改旧账单error | 设计补齐，实施待做 |
| relation_complete不接真实负责人或Sandbox；旧seed拒绝新谱系 | §6定义同run从完整说明书开始，需求审查暂停/恢复及谱系核对，真实调查/负责人/Docker/外部验收另接线 | 设计补齐，实施待做 |
| O列表whole-field与N逐项指针不同，强制展开可能20项超过8targets | 撤回强制统一引用语言；保留原合法语义并公开为流程包变量；5项中性探针作者/审核者均执行 | 已修订并复核；不得单组件归因 |
| “不能跨阶段转移”与同run共享一次纠错矛盾 | 明确同run跨阶段共用，禁止跨run/组；诊断无纠错 | 定向回读关闭 |
| 多SELECT没有显式BEGIN，不能称一致快照 | sqlite mode=ro＋query_only后BEGIN；重跑审计，输出与原报告逐字一致 | 已修复并复测 |
| required-missing可能成为新增业务文本的入口 | 机械键名仅限唯一定位/原值保留；缺业务定义终止，不开放业务树重写 | 定向回读关闭 |
| 模型字段数量口径 | 实测14个模型字段＋host version=15；正文修正，不引入第15个模型必填字段 | 已修订并复核 |
| 旧38次资金缓冲并非可执行/充分路线 | §6/7明确后续37普通＋共享1纠错仅占位；O胜出分支也核算；费用/请求/输入输出均须准入 | 设计补齐，容量/充分性未验证 |

定向复审后只删除“统一指针待实现”的旧措辞，没有新增实质策略；审核者明确此残留修正不需再开风格审查。

## 本轮实际离线检查

### 独立既有代码回归

审核者在冻结产品代码上执行：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src \
  /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/python \
  -m pytest -q -p no:cacheprovider \
  tests/unit/test_relation_contract_v2.py \
  tests/unit/test_relation_contract_consistency.py \
  tests/unit/test_relation_dynamic_schema.py \
  tests/integration/test_relation_v2_runner.py \
  tests/integration/test_relation_recalibration_runner.py
```

**78 passed in 7.71s**。运行时与测试源码未改；假传输不调用模型，不访问原费用账本。此结果只覆盖旧实现。

### 作者现有容量复验

使用现有`scripts.relation_reasoning_preflight`，参数`--approved-v29 --contract-v2 --historical-checkpoint <run24只读state.sqlite> --output docs/reports/gate_a_interface_existing_capacity.json`；Python wrapper将`socket.socket.connect`改为立即拒绝，假传输不出网。历史34条只用于容量压力，不作为新运行种子或调优答案。

[四类报告](gate_a_interface_existing_capacity.json)均满足现有上限及10%余量：小案例最大wire34,441字节；40条S1/S2压力157,694；40条完整8条款154,634；历史34条完整8条款166,866。实际graph均为RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED；不能计作真实模型完成或新合同准入。

### 引用表达及字段计数

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. \
  /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/python \
  docs/audits/gate_a_interface_reference_probe.py
```

[5项探针](gate_a_interface_reference_probe.json)符合预期：O完整20项列表接受；O展开20targets拒绝；N列表null拒绝；N展开20targets拒绝；N最后一项index19接受。作者执行脚本；合同审核者另用内联探针独立执行，未覆盖或改写报告。所有通过均只表示引用/类型合法，不是业务语义通过。

### 账本、算术及文档

```sh
PYTHONDONTWRITEBYTECODE=1 \
  /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/python \
  docs/audits/gate_a_interface_budget_audit.py \
  --ledger <唯一原gate-a-stage-issue30/gate-a-issue30.sqlite> \
  --output <新的审计输出路径>
```

只读汇总及所有表内容哈希前后相同；BEGIN修订后输出与已存[预算报告](gate_a_interface_budget_audit.json)逐字一致。预算审核者从原账本mode=ro独立核对历史汇总，并用不导入作者脚本的算术重算所有分项/分支/阈值，全部相符。合同审核者另调用纯arithmetic函数与报告比较相符。

当前48runs/393requests，391SETTLED、2历史UNKNOWN、0PENDING；原计划和所有历史表未改。新方案实验上限累计¥40.459054；含完整路线假设N为¥55.539870、O为¥57.210174。已核对官方单价/输出口径。文档相对链接、JSON可解析、语法与`git diff --check`在交付前检查。

## 保留的失败和未验证

- 作者尝试另用标准Python `jsonschema`重跑35组native验证，当前共享及bundled Python缺该依赖；离线uv尝试被缓存写权限拒绝，bundled Node也无Ajv。没有安装依赖或扩大缓存权限；**本轮标准JSON Schema验证未重跑**。host向量包含于78回归，旧标准验证报告保留，不能说新标准验证通过。
- 新薄schema、32项/8KiB反馈、掩码执行、纠错计费/恢复、同run交接、O全范围、完整闭环容量尚未实现或运行；方案明确列为后续门槛。
- 10接口族、20k兼容性输入、190k纠错、37后续普通请求为预算假设，真实代表载荷/容量/步骤充分性未证实；不能用预算算术替代这些检查。
- 当前实际API授权仍暂停；不自动迁移59run/441请求，不把历史UNKNOWN释放，不自动追加校准，不提高¥40总帽。

负责人应决定下一段离线实施范围，以及原规模对照是否仍为完整Gate A强制前置。若选择缩减研究，需新范围方案；若保留原规模，在验证新容量并得到全额资金准入前仍不调用。不得因此降低GA-AC-01～10。
