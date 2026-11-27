# Gate A 优先交付：离线实现与审查记录

2026-10-25。代码起点 `e693a9af365988fcdc1a2d4faa31faaf209ccf24`，分支 `issue30-relation-reasoning-20261024`，Draft [PR #38](https://github.com/yuhong-zhang202/ADA/pull/38)。PR基分支为 `issue32-plus-controlled-20261024`；只读核对的远端main仍为 `0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`，不把main误作本PR基分支。

本轮负责人让实现负责人决定路线，并要求参考项目内 OpenAI/Anthropic 资料。采用[优先业务交付路线](../GATE_A_PRIORITY_DELIVERY_PLAN.md)，取消原O/N正式比较的强制前置；比较研究没有被记为完成。[参考资料独立复核](gate_a_priority_reference_review.md)支持收敛现有Harness和接口，不能据此认为Plus已具备合格的业务推理能力。

**当前为离线候选；付费启动 NO-GO，Gate A仍75%工程估计，未验收。** 本文的测试、假模型/假需求审查、软件数据检查均不构成新业务PASS。没有加载凭据、发起百炼请求、修改原累计账本或释放历史UNKNOWN。

## 2026-10-25：实际入口与流程定位补充

新增 `gate-a priority` 入口，提供 `prepare`、`preflight`、`run`、`review`、`export-stages`。准备及前检使用 SQLite `mode=ro` 和 `query_only`，不实例化写账本；运行须先检查可信授权与显式执行选择，当前 `AUTHORIZATION=None`，在写账本、建 run 或访问传输前拒绝。`COVERAGE_ADMISSION=None` 和缺少独立资格材料仍明确阻塞，准备成功不等于准入。

完整源沿用获准 environment-v4，只把已有正常规则原文绑定到推导上下文；原数据及规则不改。新进程按冻结材料重新绑定实际源、知识权限、模型原请求读取器及 host 校验。资格、完整需求、受阻恢复和修复验收四种独立审查均有交接；恢复阶段不提供暂缓授权捷径。阶段导出保存关系计划、初稿、批评、修订和最终候选，仅供开发侧定位，不向业务模型提供诊断答案。

七类中性接口材料使用实际投影和 host 校验，保留动态选择。完整载荷最大 15,161 保守 token / 16,290 字节，在每槽 20k / 256 KiB 下均留至少 10% 余量。纠错材料是单槽软件协议演练，不是已发生的付费父子请求；全新适配器可重建原请求，软件验证共七次假传输。

作者统一运行 12 个相关测试文件：**304 passed in 44.03s**，[精确命令及文件哈希](gate_a_priority_entry_tests.json)。恢复组合用临时账本、脚本模型、软件审查和沙盒替身，验证同一 run 重开后保留 FIXED 与 UNVERIFIED/INCOMPLETE，不能替代真实模型或新入口真实 Docker 实证。[验收能力审计](gate_a_acceptance_capability_audit.md)另由主实现者只读重跑，JSON/Markdown 逐字节一致、源未变；该审计不是业务验收。

本次新增实际差异为 `f0bf875` 相对 `53f734e`，仍待专门 Codex Review；既有模块的无发现结论不覆盖新入口。首次本地审查在 app-server 初始化前因沙盒权限失败；申请限定执行权限后，自动审批拒绝向现有 ChatGPT Codex 服务发送本次新提交，认为旧授权仅覆盖当时审查。已向负责人请求本次差异、必要相关源码及脱敏报告的限定授权；没有绕过拒绝或将启动失败记为审查完成。原失败日志保留于本机 `/private/tmp/ada-priority-entry-review-f0bf875.log`。

负责人随后明确回复「授权」。已按该限定范围启动真实本地 Codex Review，受审 `34e9f6f` 相对 `53f734e`，涵盖新入口及退出码修复；仅必要相关源码和脱敏软件报告，不读取密钥、原始数据、评分答案或 `.local`。进程已退出 0，[完成报告](gate_a_priority_dedicated_review_34e9f6f.json)记录未发现可确认 P0–P2；审查者未重跑测试，AI无发现不代表业务通过。这项授权不恢复百炼调用。

独立资格案例、充分的条件到检查准入、最终材料冻结和真实流程仍未完成，不申请恢复调用或追加费用。用户对新的代码审查外发确认只影响专门审查，不会授权百炼调用。

后续真实环境离线前检发现命令行退出码缺陷：`prepare` 已打印成功 JSON，但入口返回 dict，被安装的 console wrapper 传给 `sys.exit()` 后退出为 1。先新增两项回归并确认旧实现失败，再改为打印 JSON 后返回 0；命令成功仍与 JSON 中的 NO-GO 分开。修复后四文件 **110 passed in 5.80s**，[失败及回归收据](gate_a_priority_cli_exit_regression.json)保留原失败；这项修复已纳入上述 `34e9f6f` 专门审查。

[真实环境零 API 前检收据](gate_a_priority_actual_preflight.json)：实际安装的 CLI 在获准 environment-v4、未改方法正文及原累计总账上分别完成 `prepare` / `preflight`，退出 0、stderr 为空。完整八条款的实际首个推导请求仅做序列化：12,569 保守 token / 16,419 字节，满足 20k 上限及至少 10% 余量；不是全部阶段或模型输出的容量保证。原总账逐表哈希前后一致，仍 48 runs / 393 requests，占用 ¥22.119246，源未变，未加载凭据或发 API。真实前检仍列出未授权付费、覆盖准入待定、资格材料缺失三个阻塞，正式结论未提升。[首次退出码失败](gate_a_priority_actual_preflight_before_cli_fix.json)单独保留。

未改通用方法正文或增加业务提示；知识权限仅沿用已获准方法材料的 ADA 外发范围，企业规则文档仍不授予知识工具云端读取。它不授予付费运行、源码外发或专门审查权限。资格案例须在方法与提示冻结后独立准备；本次不在仍可能因专门审查修改的接口上提前生成正式资格案例。操作和停点见[运行清单](../GATE_A_PRIORITY_RUNBOOK.md)。

## 补齐离线能力准入与资格材料来源

`34e9f6f` 专门Review完成后，最小补充将关闭占位改为[受证据约束的离线能力判定](gate_a_priority_coverage_admission.md)：确认现有程序可保留混合终态，不预签实际需求、数据结果或付费；真实条件到检查的充分性仍在run中独立审核。原环境和检查目录未改，主编码修复必需。该追加改动单独定向复审，不能沿用旧无发现结论。

准备新资格知识资料时发现来源错误：新case的规则正文配上了原环境rules文件的来源/hash。软件回归先复现，builder现将资格规则绑定`case:rules`和该对象准确hash，校验声明正文一致；普通CatalogSource保留实际文件字节hash。未改方法、语义提示或评分标准。

主实现者统一五文件 **131 passed in 8.01s**，[命令与工作树hash](gate_a_priority_admission_provenance_tests.json)。仅临时账本和中性软件材料，不是业务验收。独立新案例准备发现子代理自动收到高层历史评估摘要，已停止且未产出case/rubric；不能将该作者的材料称为隔离资格案例。后续使用明确禁用记忆注入、无历史上下文的独立准备会话，先检查其实际执行与材料隔离；尚未产生资格模型输出或百炼调用。

## 本次准备收尾

`2f9331a` 相对 `34e9f6f` 的[定向专门Review](gate_a_priority_dedicated_review_2f9331a.json)退出0、无确认P0–P2；审查者核对测试收据文件hash但未重跑测试。来源修复的作者修前反例为4失败/3通过，修后126项组合通过，只有工具执行记录、没有独立持久日志；主实现者另保存131项统一回归日志/hash，不补造原日志。

[独立资格材料收据](gate_a_priority_qualification_preparation.json)：改用两个单独Codex会话，关闭记忆注入、用户配置、项目说明自动读取和工具；日志均完成且无工具项。正常case 5,463字节，评分host-only；方法与语义代码88文件在准备前冻结且未改。材料核查发现一项评分误拒，正常case保持不变，原核查者唯一一次定向复核后确认修订材料可用于本案例的有限资格验证；原报告/评分均保留。26处评分依据已核对实际路径和精确引用。此处是材料质量检查，不是模型候选的两份独立需求评审，后者还未开始。

关闭记忆注入的依据为[官方配置说明](https://learn.chatgpt.com/docs/config-file/config-reference)的 `memories.use_memories=false`；仅本次CLI传参，不改用户全局设置。实际日志和作者声明支持本次隔离范围，不宣称能证明供应商所有隐藏上下文完全不存在。

[最新真实只读前检](gate_a_priority_final_materials_preflight.json)中，实际安装CLI准备及前检均退出0、stderr为空；原总账逐表和原源未变。资格/八条款首请求分别13,740/12,569保守token，均保留10%余量，host评分与能力审计未进入载荷。唯一前检阻塞为 `priority_paid_window_not_authorized`，仍未加载密钥或发百炼请求。[新资格压力适用性](gate_a_priority_qualification_capacity.json)另检查五步普通和完整纠错载荷，保留40条中性需求、32项操作/64条关系/40条评语；全部普通步骤和1错完整纠错满足10%余量，32错样本触发既有反馈上限后终止，未截短放行。该overlay不证明业务合同合法性或任意真实输出可容纳。

[可审查的恢复申请](../GATE_A_PRIORITY_EXECUTION_APPROVAL.md)保留原¥40、51新增/444累计请求及严格停止条件。此前授权仅解除代码Review外发阻塞，不授权恢复百炼；真实语义、主例修复与实际验收尚未完成，75%不提升。

## 已落地的边界

- 薄接口只绑定唯一工具、恒空证据和确定的版本hash；全部业务字段与动态选择由模型生成。原wire单独结算，host解释与原请求绑定，完整host校验仍是权威。
- 一次纠错的公开错误收集、字段掩码和持久化协调器已实现；超过32项/8KiB、错误歧义、语义改写或不能确定安全改动范围时终止。旧失败响应保留，不允许用纠错补业务答案。
- 完整八条款候选在同run暂停等待host登记独立需求审查；通过才调查，需求修改后须再审。旧实验runner仍终止于候选，不伪装完整运行。
- 新预算纯策略固定9个运行单元、51新增请求、累计444；资格与完整run各最多一项纠错，负责人最多4次共享完整run池。`can_send=False`、发送入口拒绝，不能作为付费许可。

## 作者验证与独立意见闭环

模块独立审查由本任务内与作者分离的Codex子代理读取实际代码、运行测试和构造反例；不是作者自检，也不冒称GitHub专门Review、独立业务验收或人工批准。最终运行器变更仍需适用组合验证和专门实际差异Review。

| 实质发现 | 修复与复核 | 状态 |
| --- | --- | --- |
| 同run恢复没有充分核对原wire/投影与模型动作，可能接受伪造解释 | 从实际SETTLED原请求按冻结配置重建投影与薄接口绑定；核对原wire、host动作与别名解析。独立原反例得到 `delivery_original_request_binding` | 已修复并独立复核 |
| checkpoint可注入调查证据或discovered状态 | 从action/gate/execution/evidence事件链复算，验证来源、顺序和引用 | 已修复并独立复核，原反例拒绝 |
| checkpoint可把累计工具数11回退到0 | 从实际事件链复算工具/模型/负责人/错误计数；所有阶段保留40工具帽 | 已修复并独立复核，原反例得到 `delivery_checkpoint_tool_calls_changed` |
| 已验证的纠错可在业务状态变更后按旧envelope重放 | fingerprint绑定全部业务checkpoint，仅排除协调器自己管理的三个字段；发送前/恢复/完整校验后检查实时状态、权限和父子账本行 | 已修复并独立复核，原反例得到 `repair_business_checkpoint_changed`，没有第二次发送 |
| 100k普通后续投影及部分120k场景未满足10%容量余量 | 无损重复文本引用，完整候选和反馈仍保留；选160k后续、190k唯一纠错并重算全窗口费用 | 测量夹具通过，原失败保留；不保证任意输出容量 |
| 新预算桥把已SETTLED但host纠错校验失败的子请求当作成功，放行普通后续 | 必须有唯一host验证事件和结果，核对原文/修改范围/计费；缺失、篡改或terminal stop均拒绝新普通请求 | 已修复并独立复核，正式入口仍禁发 |
| 新预算桥升级后将历史指纹常量当作当前校验，等额修改旧响应/error未拒绝 | 每次准入重算升级前各表原有行；唯一合法plan变化须还原到精确的amend前原文，支持进程重开 | 已修复，原反例独立复验拒绝；未改原账本 |
| 纠错已结算但host结果尚未持久化时中断，新的阻断检查也误挡了恢复读取 | 区分已有原文的只读恢复与新请求发送，允许重新host校验但不能重发或跳过失败 | 已修复并独立复核，已结算只读恢复无重复发送 |
| 纠错只读溯源没有核对保存的容量配置与实际预留，子请求输入帽被改成1仍可读取 | 父子分别核对冻结窗口、预留及实际计价、完整wire容量和10%余量；18个配置变更及2个完整载荷容量反例 | 已修复并独立复核，原反例拒绝；未新增发送 |

第一次同run审查由 `/root/priority_delivery_review` 完成，三个反例先失败再修复，定向复审无剩余P1/P2。纠错协调器和公开诊断的定向独立复审由 `/root/offline_contract_review` 完成，189项相关测试及3个独立反例通过；歧义anyOf、非法字段及答案泄露边界未放宽。这里的189项含预算测试，与其他数字有重叠，不相加成总数。

预算策略另由 `/root/priority_delivery_review` 独立审核：29项单测通过；独立遍历资格/完整run的42个纠错位置，构造51槽全额消耗、共享4次owner情形；第52请求、重复纠错、额外run都拒绝。九个运行单元均禁发。纯函数不能证明调用方给出的review摘要真实；未来接线须在原账本锁内读取完整记录、UNKNOWN和总量，并核验审查来源。

阶段性作者组合回归为 **388 passed in 24.69s**（运行器继续接线之前）：thin合同/适配器、纯纠错/公开诊断/持久化、same-run交接、真实临时账本、relation动态合同/graph/runner、Gate A route/recovery。组合使用本地假传输，不等于真实模型或Docker验证。新接线后的实际结果另行补记，不能沿用该数字证明后续变更。

首次最终组合得到1123通过/3失败：一项为上述已结算纠错恢复回归；另两项多进程测试失败源于作者的临时pytest包装器缺少`__main__`保护，子进程递归启动测试。已修复临时包装器，仓库断言未改，并确认无残留子进程。此失败保留，最终修复结果另行记录，不能把测试工具问题说成业务能力问题。

新增完整连接验证 **5项通过**，另实际运行 `scripts/priority_delivery_offline_probe.py --docker`。使用原 `CatalogSource` 八条款、真实薄接口/临时账本/图/host审查登记，21次假传输（20 ADA＋1负责人）、22次工具执行后生成实际Docker产物；23项容器外数据检查通过，源文件未变，重放无新增请求。计数回退、批准变更、沙盒失败、产物篡改有负例。Docker 29.5.2/linux/aarch64，沿用ADA专用socket和环境白名单，Python网络禁用。[脱敏收据](gate_a_priority_docker_wiring.json)记录源码与产物hash。

该收据显式为 `SOFTWARE_FIXTURE_NOT_GATE_A_PASS`、`real_business_acceptance=false`。模型候选和语义/覆盖评审是软件替身，不能把测试中的 `REQUIREMENT_ACCEPTANCE_COMPLETE` 当真实业务结论；固定190k软件预算也不证明新窗口生产准入已经接通。此次验证覆盖正常连接，后续纠错路径连接另行验证。

纠错连接完成后，作者新增11项真实Graph/临时账本集成，验证父失败保留、最终实际child原文/投影/用量绑定、两处崩溃恢复无重复发送、默认关闭及拒绝语义改写。v30融合另验证20k普通→190k纠错→下一普通100k，190k配置仅在持久claim后取用。配置溯源P2修复后259项受影响回归通过；独立定向复审另跑93项并复验原反例，临时账本dump未变、发送次数仍2、adapter当前配置恢复。所审 `readiness_model.py` SHA256为 `7364eddf32848b76c332d88abab1c76e926d9dbff92a26252c6c0b4dca2af970`。这些计数有重叠，不相加。正常Docker已在该最终适配器上复测通过，仍为23项容器外数据检查；收据保留前两次软件验证的hash。容量复测全部case/测量/纠错检查与前版逐项相同，仅更新源码hash。

预算接线最终使用原StageLedger事务/发送锁、原纠错journal及host审查登记；原账本未迁移，`AUTHORIZATION=None`。已占用新窗口的冻结模型、容量、价格、版本也按槽位逐项检查，变化后后续注册/预留拒绝。作者215项相关回归后，由 `/root/priority_budget_final_review` 独立重跑145项（15.85秒）并复验原P1/P2、已结算恢复及配置变化反例，均通过。受审runtime SHA256为 `9e1a886d56a5b69de9ebbfc1dd141092193e50279d5ce3394d00487fed31626d`。历史完整性封存原有行，并非禁止辅助表未来任何追加；额外探针未证明新增旧ID关联行能改变当前费用或发送权限，保留这个限定，不泛化为本机数据库防攻击保证。

独立预算复审实际命令：

```sh
env -u DASHSCOPE_API_KEY -u OPENAI_API_KEY PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. \
  /Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/unit/test_priority_delivery_runtime.py tests/unit/test_priority_delivery_budget.py \
  tests/integration/test_priority_thin_runtime.py tests/integration/test_contract_repair_session.py \
  tests/unit/test_stage_window_funding.py tests/unit/test_relation_budget.py
```

最终冻结组合覆盖48个适用测试文件，**1133 passed in 75.54s**，无失败。临时包装器删除真实provider变量并拒绝socket连接，多进程入口有`__main__`保护；测试路径、实际包装器、代码hash及JUnit/log hash见[最终测试收据](gate_a_priority_final_tests.json)。包含新旧预算、StageLedger跨进程、thin/纠错/恢复、relation graph/runner、Gate A route/recovery/delivery及验收边界，不把重叠的局部测试数字累加。专门实际差异Review仍在提交后单独登记。

## 容量、标准Schema与资金

[标准Schema报告](gate_a_thin_native_contract_audit.json)使用审计专用的 `jsonschema==4.23.0` Draft202012Validator，35组native/host向量全部按预期，host合法候选可经thin往返保持完全一致。网络禁用，不改变仓库或共享环境依赖；它不是供应商解码器兼容性证明。

[最终模块容量报告](gate_a_priority_capacity_audit.json)保留49项普通输入、58项完整纠错、13项反馈超限终止。历史34条只作容量压力、不作新运行种子。普通后续160k及唯一纠错190k的测量夹具可容纳；100k/部分120k失败、[去重前失败](gate_a_priority_capacity_before_interning.json)和[最终重跑前快照](gate_a_priority_capacity_pre_final_20261025T112934Z_f5a56b87c9d1.json)均保留。进一步代码变更须更新容量hash或明确适用范围。

[原账本只读核算](gate_a_priority_budget_audit.json)：48runs/393requests，391SETTLED估算¥21.815982，2UNKNOWN预留¥0.303264，0PENDING；占用¥22.119246，剩余¥17.880754。读取采用mode=ro、query_only与BEGIN一致快照，所有表hash不变。

2026-10-25再次核读[官方计价](https://help.aliyun.com/zh/model-studio/model-pricing)：北京固定 `qwen3.7-plus-2026-05-26` 输入≤256k时¥2/百万输入、¥8/百万输出（含思考）。不计折扣/赠金。新路线最坏¥17.857584，历史加新路线最高¥39.976830，仅余¥0.023170。该价格核对不是平台账单核销，也不是请求成功保证；首次付费前仍须核价。

## 专门实际差异Review

已通过本地 `codex review` 对固定代码提交 `dd138a1ac3d5fba82628e2c8d02295446d9555d2` 相对 `e693a9a` 的实际差异完成审查（进程退出0；只读；无业务API）。[原始完成报告](gate_a_priority_dedicated_review_dd138a1.json)有1项P1/2项P2，不能把模块复审无发现代替此结果。

- P1：准入摘要必须绑定实际资格候选和两份独立原始评审/争议结果；仅格式正确的hash不足。已补齐host证据登记及消费时再核对；资格五步按原始请求重放，两份完整报告必须绑定同一实际候选和材料。
- P2：负责人纠错承诺没有对应接线。实现负责人选择当前窗口明确为ADA-only纠错；负责人合同失败即停，策略已同步在预留前禁止owner纠错，普通4次及共享普通池不变。该处理不降低业务验收标准。
- P2：同run恢复的model_usage需与原账本逐项核对。供应商整包摘要无法从只保存wire文本的账本重新计算，已改为绑定可重建的已结算用量/内容摘要，保留旧模式兼容；动作前遗留响应/用量也核对，不能只验证正常最终动作。

以上三项修复的51文件组合 **1192 passed in 90.73s**，受限Docker软件链路再次通过23项容器外检查，容量测量与前版相同；[测试与代码hash](gate_a_priority_reviewfix_tests.json)对应此轮实现。1133项通过对应先前dd138a1，不覆盖本轮代码。

资格评审的有限定向复审已实现：原两名评审各最多一次，绑定同一冻结候选/材料、自己的旧报告hash与原文依据，追加保留全部旧失败及争议；只有两名最新完整报告均通过、无实质问题或未决项才准入。第三人、额外轮次、伪引用、旧报告变更、未完成复审均拒绝。最终相关8文件 **204 passed in 32.17s**，见[定向测试收据](gate_a_priority_final_revision_tests.json)；与1192项重叠，不相加。host登记外部身份/完成是信任边界，不把两份AI意见当客观正确证明。付费启动仍NO-GO；后续固定提交的定向专门复审见下文。

`8bc6ef7`的[定向专门复审](gate_a_priority_dedicated_review_8bc6ef7.json)确认原三项主要处理已落地，但新增一项P1：仅引用原报告任意一句不足以证明旧问题被逐项处理。作者实际复现了“2条finding+1条dispute，仅引用assessment一句即可获准复审”的失败反例。修订限定为本人原报告hash及每个问题的字段位置/内容hash，唯一且全覆盖；未决数超可定位问题数直接停止。原审查、失败和204项旧版结果保留，最后6文件相关回归 **162 passed in 27.72s**，见[逐项复核测试收据](gate_a_priority_itemwise_reassessment_tests.json)；`a8746eb`的[限定专门复审](gate_a_priority_dedicated_review_a8746eb.json)已完成，未发现该P1修复及直接回归范围内的剩余可操作问题。程序核对的是处理记录的完整性，处理说明是否正确仍由独立评审负责。

## 保留限制

新窗口的账本准入、逐位预留、冻结配置和已有Graph已完成离线接线；标准付费入口未启用，原账本未迁移，授权常量仍为空。原八条款Docker软件探针使用静态测试账本；新窗口另有真实临时SQLite/Graph融合测试，不能混称生产模式已经完整运行。后续还须冻结中性接口材料和独立资格案例、执行清单及其审查记录，再取得恢复付费的明确授权。新模式的自主模型需求质量、模拟负责人真实响应、同版真实沙盒/独立验收闭环，以及GA-AC-03/07/08/10剩余证据尚未通过。本轮不要求负责人再次选择路线；只有准入包和实际差异审查完成后，才提出恢复付费的最后决定。

语义失败时停止窗口、分析能力或任务拆分；不修改标准、回灌答案或继续扩纠错器。没有合并PR、关闭Issue #30或启动Gate B/C。

## 历史模块离线收尾（新入口前）

代码受审链为 `dd138a1 → 8bc6ef7 → a8746eb`，原1P1/2P2及新增逐项复审P1的报告全部保留并完成限定处理。最终源码由原1192组合、204受影响测试及最后162项回归按各自hash覆盖；这些数字不能相加。最终追加仅为审查/状态文档，未再改产品代码。收尾再次只读核算原账本，全部表hash及预算报告与前版完全一致：48runs/393requests，占用¥22.119246，2UNKNOWN预留¥0.303264，新百炼调用0。

当前结论为离线实现及限定代码审查完成，付费启动仍NO-GO；中性接口材料、新独立资格案例/评分、执行清单及其检查仍须先冻结，才提出恢复付费的最后决定。暂不申请追加预算，现有限定路线最坏累计¥39.976830；不能据此保证业务成功。Gate A保持75%工程估计、未验收。

本次交付材料只读核对还发现冻结hash命名歧义：CLI报告规范化JSON摘要，收据顶层原同名字段实际记录文件字节SHA256。已分别改名并从同一原文件重算两者吻合；原CLI结果未改、没有重冻。此为证据标签修正，不是新运行。
