# 新资格正常材料：离线容量复核包

本目录提供本次容量测量实际读取的正常材料，逐字复制并列出 SHA-256。业务事实为显式模拟，别名和少量规格保留原有公开素材派生分类；`real_material=PARTIAL` 不变。不含原始 CSV、私有 lineage、评估真值、评分表、历史候选、诊断或凭据。`environment/sources/identities.json` 是允许正常调查的产品主数据，不是隐藏评分答案。

`case.json` 是新的两条款资格输入；`environment/` 是完整八条款使用的既定正常环境。两个 `corpus.json` 分别包含冻结通用方法和各自正常规则。`capacity-grants.json` 只供禁网容量脚本读取正常文档；`runtime-denied-grants.json` 是准备阶段的拒绝cloud清单。这些文件没有付费授权效力，也不是允许业务模型读取本目录所有文件的通行证。

在仓库根目录，先安装锁定的开发环境（包含 `jsonschema==4.25.1`；仅安装运行依赖不足以复现标准 JSON Schema 检查）。本次测量使用 Python 3.12。以下输出路径必须尚不存在：

```sh
uv sync --locked --group dev
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. .venv/bin/python docs/audits/prepare_source_edges_capacity_inputs.py --output /tmp/source-edges-capacity-freeze.json
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. .venv/bin/python docs/audits/gate_a_representation_capacity.py --representation shared-context-source-edges-v3 --normal-freeze /tmp/source-edges-capacity-freeze.json --output /tmp/source-edges-capacity.json
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. .venv/bin/python docs/audits/gate_a_source_role_capacity.py --normal-freeze /tmp/source-edges-capacity-freeze.json --output /tmp/source-edges-role-capacity.json
```

准备脚本核对全部归档文件摘要及两种来源/知识库身份，仅生成绑定当前检出路径的容量配置，不读取原StageLedger、评分、Key或调用模型。两个容量脚本沿用禁网保护。原861项、48个预期终止和6个语法极端结果保持；角色补测另计72种规划出错位置，重复项不相加。

[原始测量摘要与逐项结果](../gate_a_source_edges_qualification_capacity.json)仍指向本次实际运行。换检出目录后，配置中的绝对路径和freeze摘要会变化；底层正常文件、来源版本、规则/说明书摘要和知识库身份应与归档一致。本次已验证路径重绑定后的这些身份一致，没有把该检查声称为再次重跑完整容量矩阵。

[脱敏材料核查记录](../gate_a_source_edges_qualification_preparation.json)记录原作者/核查者会话、初审NOT_READY、仅评分表的修订位置与前后摘要，以及原核查者的READY复核。正常case始终未改，无模型候选。完整host评分和原评审文本按该收据列出的路径留在验收主机，仅供获准验收者查阅；不发布到本容量包，不提供给ADA。
