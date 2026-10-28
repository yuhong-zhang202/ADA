# Gate A 可逆表示离线实施

2026-10-28。负责人已在当前会话批准 [b8445f1 方案](https://github.com/yuhong-zhang202/ADA/blob/b8445f1/docs/GATE_A_REPRESENTATION_DECISION.md)的离线实施、整体验证和专门 Review。**实现 `061ab612a66c921e0efc14bddbf245b80a6380fe` 的两套必要容量矩阵均为 GO_OFFLINE_CAPACITY_ONLY；专门 Review 完成、无可操作发现。** 没有付费调用、加载 Key 或修改原账本。Gate A 约 82% 工程估计，未验收；旧资格双 NOT_MET 仍然有效。

## 实现与边界

新增显式 manifest 配置 `relation_representation: shared-context-fields-v1`，要求既有 `relation-reasoning-v3` 和 `normal-source-review-v1`。缺省保留旧接口；显式 null、未知版本或不相容组合拒绝。仅关系六步使用新表示，后续调查、负责人、权限和独立验收继续使用原合同。旧付费入口明确拒绝新配置。

同一请求的 `context_encoding=shared` 只共享完全相等的字符串、数组和对象，`shared` 表完整随请求发送；表内值按字面值解释，不递归引用。按固定对象键顺序分配编号，重开 SQLite 后仍产生相同投影。实际字节和保守输入计数均减少时才选择 shared，否则使用同版 plain；字面引用标记冲突也保留 plain。原文、值和数组顺序不变，每次生成都检查还原相等。critic 的字典只来自其已隔离的正常资料和完整候选。

输出 schema 和提示共同声明固定 17 项短字段名，详见 [ALIASES](../src/ada/adapters/relation_representation.py)。主机先验证短名结构，再机械回译，继续原业务合同。引用、字段枚举值、正文和顺序不改。原 wire 留在账本，完整 canonical Action 留在主机解释；既有绑定增加版本、输入编码及哈希、别名表哈希，继续绑定 schema、原投影、请求和状态。纠错完整保留实际短名父响应及父请求，诊断先撤销映射归组再翻译字段名，许可位置和引用集合保持原义。未知、重复、越界及陈旧绑定拒绝；语义缺口不因此获得纠错许可。

没有改变六步、暂存/全局提交、调用数、工具数、超时或容量。输入 20k/100k/120k/100k/160k/100k，纠错 200k，请求 262,144 字节；输入与请求仍留 10% 余量。输出 12,288 token、读取 65,536 字符。没有增加分块调用、事实注册表或语义去重。

## 证据与适用范围

- [容量收据](reports/gate_a_representation_capacity.json)：中性和正常覆盖各同一 861 必要形态，均 861 通过、0 失败；与旧矩阵逐项形态身份相同，两套重叠不相加。各 48 预期终止保留，语法极端仍非全覆盖。收据保留每项必要结果、极端结果、哈希和独立选取的阶段最大值。
- 中性最重全局修订 **129,441**、完整纠错 **164,455**；正常覆盖分别 **129,107/164,121**，低于原 **144,000/180,000** 余量门槛。最大父响应 **63,627** 字符，余 **1,909** 字符（约 2.9%）。这是必要压力形态及保守 UTF-8 字节＋512 计数的离线容量通过，不证明任意合法输出可容纳或真实模型一定在输出 token 内完成。
- [556 项受影响回归](reports/gate_a_representation_tests.json)通过：短名/原名、配置、逐来源、暂存、有限纠错、原始响应、恢复、动态工具、归组及独立验收交接。与早期局部运行及旧 113/162 项有重叠，不累加。首轮发现引用编号受 JSON 键顺序影响，已修复；新增测试同名导致收集失败也已修正。第一次未完成矩阵已中止，不作为通过证据。
- [真实 Docker 零 API 全链](reports/gate_a_representation_docker.json)：8 条款前缀12请求，完整22次软件 transport、1次软件负责人；实际产物23项容器外检查通过、源不变。模型、负责人和语义评审均为软件替身，**不是 Gate A 业务 PASS**。回归同时保留计数回退、批准变化、沙盒失败和产物篡改的拒绝路径。
- [历史只读核验](reports/gate_a_representation_history.json)：12上下文、5个真实关系流程重放、7个历史接口核验；账本/日志不变，旧双 NOT_MET 仍拒绝完整准入。[账本副本](reports/gate_a_representation_budget_copy.json)同样拒绝新配置，原文件哈希不变。

复现沿用项目 Python 3.12 环境，设置 `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:.`。运行 `python docs/audits/gate_a_representation_capacity.py --output <新文件>`；正常覆盖追加 `--normal-freeze .local/gate-a-staging-paid-20261028/freeze.json`。运行 `python docs/audits/gate_a_source_review_full_route.py --representation --docker --output <新目录>` 复现 Docker 软件链。测试命令及文件列表在测试收据。历史命令见原 [source review 执行记录](GATE_A_SOURCE_REVIEW_EXECUTION.md)，本轮重新运行并另存新收据；不更改旧收据。

## 费用、审查与剩余工作

原账本仍为 **422 请求/60 runs、¥23.180716**，包含两笔 UNKNOWN 的 ¥0.303264；本轮百炼新增 **¥0**。旧窗口已终止且程序拒绝新配置。若将来同帽新窗口获批，唯一资格7请求＋语义通过后完整39请求，条件性最坏增量¥17.525664、累计¥40.706380；累计468请求/62runs、输入8,767,170/输出1,848,002 token。2026-10-28 已重新核对[官方价格](https://help.aliyun.com/zh/model-studio/model-pricing)：固定 qwen3.7-plus-2026-05-26、北京、输入不超过256k，输入¥2/百万、输出¥8/百万 token；不计优惠或缓存折扣。完整算术见[获批方案](GATE_A_REPRESENTATION_DECISION.md)。这里不是运行授权，也没有改任何总账限额。

[专门 Review 收据](reports/gate_a_representation_code_review.json)：本地 Codex Review 检查061ab61实际差异及相关调用链，无可操作发现，另跑320项定向单元测试通过；受只读环境限制，未重跑写盘集成测试及容量矩阵。该320项与作者回归重叠，不累加。当前可冻结通用接口并准备新的独立资格案例；旧案例只作开发资料，不能重新冒充独立验证。任何有限付费窗口另行请求明确批准。

后续独立材料准备已完成：冻结通用接口后，由独立作者与核查者准备新case；评分初核三项遗漏已由原作者修正、原核查者复核闭合，正常case和通用实现不变。新正常材料覆盖的同861项必要容量通过；正式cloud grants仍为空、无百炼调用。详见[新材料收据](reports/gate_a_representation_qualification_preparation.json)及[唯一有限窗口申请](GATE_A_REPRESENTATION_WINDOW_PROPOSAL.md)，等待负责人决定新窗口。

GA-AC-01 范围保持；02/05/06/07 的既有软件链经新接口验证，但实际模型全链仍未验证；03 需求语义不足未解决；04 真实资料仍 PARTIAL；08 正式端到端运行/就绪报告未完成；09 原账本/UNKNOWN/权限边界保持，本轮零新增；10 本轮实现与证据已交付，专门 Review 已完成，云端复核和负责人验收仍待完成。没有因容量通过而升级任何业务验收状态；不合并、不关闭 Issue、不启动 Gate B/C。
