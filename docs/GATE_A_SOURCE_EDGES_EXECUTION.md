# 来源关联一次填写：离线实施记录

2026-11-15，承接 `cbd7aff` 的[方案与设计复审](GATE_A_SOURCE_LINK_DECISION.md)。实现、整体验证及专门代码 Review 已闭合，证据初审三项问题已补齐并定向复核；最后归档换行 P3 已修复并复测；没有新增付费窗口。工程估计仍约 82%，Gate A 未验收。

## 实现和含义边界

新增显式 `shared-context-source-edges-v3`。仅规划操作与 critic finding 的来源关联用整数角色一次填写：0 为仅依据，1 为依据且被来源行选中。程序据此还原原有依据集合及逐来源关联；完整事实、适用条件、需求正文、critic 结论与独立验收门槛保留。旧版本字节解释、六步、所有容量与次数不变。

保留严格子集选择，不将全部依据擅自填入来源行；不改写旧失败候选。生成行的操作／finding 次序按声明顺序，保留集合含义而非旧数组的任意排列。critic 仍不看规划或自评，修订仍保留原始来源收据，不把它重算为新版需求已覆盖。

`contract-repair-source-roles-v3` 只扩展原一次纠错的来源键掩码。程序验证存在保留原角色的一一替换，已知键、角色数量、正文及其余内容不变；旧 true 掩码仍只接受 true。两个未知键都有完整同一可选域时，无法凭输出证明每个错误 ID 原本对应什么来源，不能把配对当成语义正确。有效键角色错误、非法角色、缺少业务事实及截断反馈继续停止，不增加轮次。

## 验证与专门审查

[代码审查收据](reports/gate_a_source_edges_review.json)：初审发现已知来源的非法角色可被通用纠错改写，以及提示与新结构冲突；`5bc5df9` 禁止角色值纠错，`5fa3a46` 按阶段明确字段，`ab7ae06` 明确整数角色例外。每次修改均复测并定向复审，最终无可操作发现。最终容量、历史副本和 Docker 收据均绑定 `ab7ae06`。审查不证明真实模型理解或业务验收。

[测试收据](reports/gate_a_source_edges_tests.json)：按测试节点去重并重新收集核对共 801 个不同节点获得通过结果：798 项来自 `15136d6`；最终实现 `ab7ae06` 重跑 233 项受影响测试，其中新增 3 个节点，其余未受影响的早期结果沿用，不宣称全部 801 项在最终提交重跑。原单元组 204 通过；随后新增 4 项边界检查的相关回归组 573 通过；六步／完整流程／恢复集成组 45 通过，角色纠错的实际 SQLite／账本重开组 4 通过。回归组与原单元组重叠 28 项，不累加重叠项。首次自检发现并修复来源行局部变量覆盖及 critic 分支 schema 定位错误，最后上述组均通过。

[完整容量收据](reports/gate_a_source_edges_capacity.json)：中性与正常材料各 861 必要请求形态均通过原门槛，各 48 预期终止及 6 个语法极端失败保留；两套重叠不计为 1722 个独立检查。提示只缩短表示协议说明，不删业务原文。必要形态的最大值如下（保守输入为 canonical UTF-8 字节＋512，另检查实际 ASCII 转义传输字节）：

| 项目 | 中性 | 正常材料 | 原门槛 |
| --- | ---: | ---: | ---: |
| 父规划响应字符 | 63,623 | 63,623 | 65,536 |
| 规划保守输入 | 17,042 | 17,583 | 18,000 |
| 修订保守输入 | 130,104 | 129,770 | 144,000 |
| 纠错保守输入 | 164,767 | 164,433 | 180,000 |

证据初审发现原 72 条规划纠错只测条款引用，未覆盖新版来源角色键。保留原 861 项后另补每套 72 条来源角色纠错，完整父请求、原响应、反馈和既定压力形态均保留，全部通过；最大保守纠错输入为中性 103,619／正常 103,285，父响应均 63,625 字符。额外驱动复用同一矩阵，其余重复结果不新增计数。正常材料收据现保留双条款和八条款的冻结摘要、实际源版本及输入文件摘要。

这些最大值仅统计必经或可达的必要形态。原报告还保留超次数后的额外压力及极端文本，不能把表格说成所有合法文本均能容纳。

[历史与账本副本收据](reports/gate_a_source_edges_history.json)：只读重建 14 个历史上下文、回放 5 个关系流程，旧双 NOT_MET 及本次首规划的 8 个错误关联保留，原投影哈希一致。原账本副本对新版、null、未知版本均以 `priority_selection_manifest_changed` 拒绝；副本及原账本／日志逐表不变。累计仍为 424 请求／62 runs、¥23.296352，包含两笔历史 UNKNOWN 预留。

[Docker 软件链收据](reports/gate_a_source_edges_docker.json)：真实 Docker 零 API 链完成 22 次软件模型请求、1 次软件负责人响应，23 项容器外实际产物检查通过。模型、负责人、语义评审均为明确软件替身，**不是 Gate A 业务 PASS/FIXED**。最初虚拟机停止，启动现有 ADA Colima 后，常规命令沙盒的 socket 权限仍拒绝访问；在获准执行环境完成验证。[本次实际软件产物](reports/gate_a_source_edges_software_artifacts/README.md)已逐字归档，文件摘要与原运行和外部验收相符，可独立重算。此前失败目录保留，未变更生产沙盒逻辑。Colima 启动日志记录将已有磁盘容量从 6 GiB 自动扩至 10 GiB，状态清单显示内存配置从 1.5 GiB 变为 2 GiB；未操作其他虚拟机，验证后停止本轮启动的 ADA 实例。

## 复现入口和当前未完成

使用现有 Python 3.12：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. ../ada-development/.venv/bin/python`。本轮日志和原始报告位于 `.local/gate-a-source-edges-20261115/`，上述公开收据提供逐项结果、复现命令和文件摘要。

- 容量：`docs/audits/gate_a_representation_capacity.py --representation shared-context-source-edges-v3 --output <新JSON>`；正常材料加 `--normal-freeze .local/gate-a-staging-paid-20261028/freeze.json`。
- 新增规划来源角色纠错：`docs/audits/gate_a_source_role_capacity.py --output <新JSON>`，正常材料加同一 `--normal-freeze`。仅另计 72 条新出错位置；原矩阵其余重跑结果不累加。
- Docker：`docs/audits/gate_a_source_review_full_route.py --representation-version shared-context-source-edges-v3 --docker --output <新目录>`。
- 历史／副本：`docs/audits/gate_a_source_edges_history.py --stage ../ada-development/.local/gate-a-stage-issue30 --runs .local/gate-a-priority-paid-20261025/runs --freeze .local/gate-a-selection-window-20261108/launch-25/freeze.json --output <新目录>`。freeze 只作为原实际历史材料，不当作当前代码的运行授权。

历史探针首次误用文件字节摘要核对 canonical freeze 摘要，随后遇到没有知识库的旧接口上下文；两处仅修审计脚本，最终只读重放和副本拒绝通过，失败日志保留。

专门代码 Review 及三项证据修复的定向复核已完成；最后归档换行 P3 已修复并复测。新独立资格材料尚待准备。当前案例已转开发资料，不可再做新版独立资格。原付费窗口终止；没有双独立语义通过就不能完整运行，任何新付费均须另获有限窗口授权。GA-AC-03／05／06／07／08 的真实需求、调查、可信修复、独立验收和就绪报告仍未达成；PR 保持 Draft，Issue 保持开放。

证据定向复核 `4c15096` 确认归档与原产物字节相同，另发现 Git 自动换行可能改变检出文件（P3）。现用两条精确路径 `-text` 属性固定原字节，分别通过 `core.autocrlf=true/false` 的 Git 检出过滤重算，两份文件均与原摘要相符。该两行属性和最终状态记录仅作作者定向复测，未再单独请求 Review；生产实现和实际产物未变。
