# 双盲评、轨迹复核与原文对照

这是评估侧证据，不能被ADA业务运行时读取，也不是业务模型可用知识库。全部业务输入是明确模拟案例；没有客户原始数据、密钥、源码或本地状态数据库。

- `artifacts/<unit>.json`：实际最终需求及正常业务输入。未完成的两次保持空候选和不评分标志。文件原样保留alpha初评匿名包字节；unit来自外层文件名，原anonymous_id对应`alpha/seal.json`。
- `traces/<unit>.json`：alpha阶段二实际收到的脱敏事件原件。保留动作、工具结果、结构检查、修订及失败，排除配置/端点/预算/费用/密钥引用和重复报告。没有将模型自审视为独立验收。
- `alpha/`、`beta/`：互不见对方结果、不同洗牌的首轮盲评；`seal.json`包含原文件SHA、匿名映射及结构/逐字引用检查。`final/`、`checks/`为各自轨迹复核后的评分及依据，`trace-seal.json`记录SHA。首轮评分均在提供轨迹之前封存。
- `blind-instructions.txt`、`trace-instructions.txt`、`output-schema.json`、`blind-rubric.json`：实际评审合同。评分标准是运行前冻结版本的投影，未事后调整。
- `reconciliation.json`：作者在解除盲态后逐项对照原文的汇总，不冒充第三份独立评审。15项标准判分分歧仍标`unresolved`，6条错误观察仍保留解释分歧。两位评审的描述性分数只是各自判断，不是最终分数。

两位评审一致认为六份完成产物均有关键条件不完整；两份未完成不评分。最终两组都未达质量门槛，因未决项所有组总分为null，不能平均或挑选某位分数宣称质量胜者。确认错误按不同最终需求/字段计数，可能共享同一根因；没有用错误个数给两组排名。V1-B批次保护措辞、D-B既存规则要求、V1R-B引用A8等解释歧义保留，不因为两个AI一致就自动接受为确定错误。

轨迹复核未改变任何标准项状态；beta补充一条V1-C无依据强制条件，完整前后文本保留在其checks/Sample06.json。两份盲评的原文件SHA均保持不变。全部最终标准项、完成标志及引文经过宿主程序校验；程序验证的是形状/引用存在，不判断语义正确。

V1R-C被拒绝reason的616字原文未进入这两份轨迹包，因此评审不能独立重新计数；宿主随后只读原始已结算响应、核对SHA并用实际Action.parse复现拒绝，证据见上级目录的delivery_formal_failure_V1R_C.json。该补充未修改原始评审或追补需求答案。

复现聚合：在仓库根目录执行 `PYTHONPATH=src:. python -c 'import json; from eval.delivery_comparison import aggregate; p="docs/reports/delivery_comparison_evaluation/reconciliation.json"; r=json.load(open(p)); assert aggregate(r["rows"]) == r["aggregate"]; print(r["aggregate"])'`。

语义复核应同时阅读正常业务规则、完整最终需求、两份原文及未决原因，不能只看汇总。两个AI使用同一Codex服务，虽上下文独立仍可能存在相关偏差；最终负责人验收另行进行。
