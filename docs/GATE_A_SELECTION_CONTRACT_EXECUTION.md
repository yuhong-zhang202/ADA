# 引用集合与固定行：离线实施证据

2026-10-29，实现 `064d571f64371857383b348511944e74cbb8164f`。负责人已授权此类离线调整自主推进，依据见[方案最新授权](GATE_A_SELECTION_CONTRACT_DECISION.md)。**新版实现、整体验证及专门Review已完成；无新付费授权。** Gate A约82%工程估计、未验收；真实需求语义及完整业务链仍未通过。

## 实现

在原表示边界增加显式 `shared-context-selections-v2`，六步和全部容量/次数保持。仅来源、条款、需求锚点这三类已有唯一性要求的引用用选中编号作键、值为true；主机按编号的字典序还原成员，不排序推荐答案。来源核对行按完整正常来源次序、处置行按冻结finding次序恢复身份。其他数组及其重复项、顺序、业务正文不变；specification_refs和dependencies仍是原数组。

新引用键纠错沿用现有一次纠错、账本和恢复机制，只允许将已定位的未知键替换为完整未选域中的不同编号。数量、true、合法键和正文必须保留；重复JSON键、无可用域、增删行、正文变化继续拒绝。原始响应不自动去重。新纠错计划使用明确版本，原绑定、诊断与已结算恢复链保持；新策略不能借用已终止窗口。

critic仍看完整正常材料及候选，不看前序规划、自评或历史答案。固定行和合法成员只提供结构保证，不证明对应业务含义正确；同轮新ID、合并总数、覆盖并集、映射、依赖及独立语义验收继续执行。

## 验证

- [740个不同测试](reports/gate_a_selection_tests.json)获得通过结果。首次综合运行739通过、1失败：旧测试传入None账本，与此前已实现的ledger.plan入口不符；只改为具有空计划的账本夹具，原拒绝断言保留，定向1项通过。该问题及原日志保留；没有把局部187/24/63项与综合结果累加。
- [两套完整容量](reports/gate_a_selection_capacity.json)：中性与正常覆盖各861必要形态全部通过，逐项身份与原矩阵相同；各48预期终止保留。两套重叠不相加。每套6个语法极端仍拒绝，不能声称任意合法长文本均可容纳。纠错使用实际新诊断、完整父请求/候选、实际绑定和修改掩码验收，不再是旧反馈尺寸示意。
- [真实Docker软件链](reports/gate_a_selection_docker.json)：完整22次软件transport、1次软件负责人响应、23项容器外实际产物检查通过，源未变。模型、负责人及语义审查均为明确替身，不是Gate A业务PASS。
- [原历史与账本副本](reports/gate_a_selection_history.json)：13上下文只读重绑定，5个真实关系流程重放、7个历史接口核验；最新失败run的原重复数组仍逐字保留。旧双NOT_MET、无新候选均保留；新策略/null/未知版本在原账本副本上被拒绝。原账本和日志不变，累计423请求/61runs、占用¥23.238648，含2旧UNKNOWN ¥0.303264。

| 实际最大值 | 中性 | 正常覆盖 | 保持的门槛 |
| --- | ---: | ---: | ---: |
| 规划父响应字符 | 64,043 | 64,043 | 65,536 |
| 规划保守输入 | 17,049 | 17,638 | 18,000 |
| 修订保守输入 | 130,493 | 130,159 | 144,000 |
| 纠错保守输入 | 165,156 | 164,822 | 180,000 |

保守输入是canonical UTF-8字节＋512，不是供应商实测token；实际ASCII转义紧凑JSON传输另算，全部必要请求也满足262,144字节保留10%余量。最大值逐类独立选取。规划响应尚余1,493字符、正常规划输入尚余362保守单位，余量有限；不据此扩大生产合同容量。

## 复现与限制

使用既有Python 3.12环境，`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:.`。测试清单及原命令见收据。容量运行 `python docs/audits/gate_a_representation_capacity.py --representation shared-context-selections-v2 --output <新文件>`，正常覆盖追加 `--normal-freeze .local/gate-a-staging-paid-20261028/freeze.json`。Docker运行 `python docs/audits/gate_a_source_review_full_route.py --representation-version shared-context-selections-v2 --docker --output <新目录>`。

历史运行 `python docs/audits/gate_a_selection_history.py --stage <原stage> --runs <原runs> --freeze .local/gate-a-representation-paid-20261028/freeze.json --output <新目录>`。历史freeze只作为原版本回放数据，未冒充当前代码执行freeze；原库只读，副本验证也不追加费用。首次脚本错误使用账本context manager，改用closing后重跑通过，失败日志保留。

完整原报告和日志在 `.local/gate-a-selection-execution-20261029/`，提交收据含完整必要项、失败/终止项和受测文件摘要。代码、测试和审计不读取Key，不向百炼发送。离线成本新增¥0；原唯一窗口仍终止，不自动重开。

## 专门审查与后续门槛

[专门Review收据](reports/gate_a_selection_code_review.json)：独立审查064d571实际代码，312项定向单元测试通过；对188afd2证据定向复核，独立确认740个不同测试、两套形态身份/各阶段最大值、121项实现与3项附加审计哈希、原账本与副本逐表一致及Docker保存产物。未发现明确可操作缺陷或实质证据错误。审查者未重跑完整容量或Docker，不替代实际模型资格和负责人验收。

通用实现已在代码审查通过后冻结，新的隔离资格材料正在准备与核查，并检查其完整容量，随后提交准确有限窗口方案。旧两次资格均为开发资料，不能复用为新独立验证。若仍保持7＋39请求和原价，条件性累计最坏¥40.764312；这里只是算术，不是新授权。

GA-AC-01～10及未达成项继续保留在PR #38。尤其GA-AC-03/05/06/07/08缺真实同版候选、调查、修复、独立验收和完整报告。PR保持Draft，不合并、不关闭Issue、不启动Gate B/C。
