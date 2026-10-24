# v2资料权限与版本链补充核查

2026-10-24；作者对63eda1d上的产品代码补充只读检查及禁网测试。没有改产品、运行接线、计划或原总账，也没有启动新付费窗口。Gate A仍75%工程估计、未验收。

## 检查结果

[新增16项测试](../../tests/integration/test_relation_v2_material_guards.py)使用临时目录生成的模拟资料，实际构造CaseSource、KnowledgeCatalog及RelationModel，不使用真实API或原账本。每个变更用例先确认合法v2请求可生成，再改变资料，分别检查请求构造与已生成请求的发送边界：

- 案例文件、内存规则、内存规格、底层来源文件变化：8项。
- 文件/内存授权撤回、知识正文版本变化：6项。
- 在新的、自洽知识快照中，分别拒绝方法文档及企业规则的云端权限：2项。防止把“快照没变”误当作“有权限”。

16项均在传输入口前拒绝，传输计数为0。socket.connect另行禁止网络。加上既有v2图回归，共27项通过，1.49秒：

```sh
PYTHONPATH=src:. ../ada-development/.venv/bin/python -m pytest -q \
  tests/integration/test_relation_v2_material_guards.py \
  tests/integration/test_relation_graph_v2.py
```

初次结果14通过、2失败：来源文件故障注入被临时夹具的只读文件模式阻止，尚未进入被测代码。测试现先断言临时文件只读，再仅修改该临时夹具权限以模拟外部写入；未改变真实源文件或产品权限。上述27项为修正后的结果，不把初次失败隐藏为通过。

## 检查链及限制

[CaseSource](../../scripts/run_delivery_comparison.py)检查原CatalogSource、规格快照、案例文件及规则；[RelationModel](../../scripts/run_relation_comparison.py)先检查知识会话，再检查来源，并要求analysis-method和enterprise-rules均获准用于cloud。父类[ReadinessModel](../../src/ada/adapters/readiness_model.py)在构造投影和调用transport之前分别执行该检查；[实际工作流](../../src/ada/agent/readiness.py)在执行动作前再次检查来源/知识会话，然后才绑定模型选择的原文。v2的来源哈希只证明所选文本和版本一致，本身不授予访问权限。

这项补充是作者检查和软件测试，不是第二份独立代码审查，也未验证真实供应商、运行中的并发撤权或所有安全边界。[原独立审查](relation_contract_v2_code_review.md)缺少CaseSource实现的限制仍如实保留；不改写其结论。测试未开放v2付费入口、未验证需求语义，也不替代下一窗口的实际runner接线审查。

原总账只读核对：46run、387请求（385 SETTLED、2历史UNKNOWN），占用¥21.899892、余额¥18.100108；0新增API、无新增UNKNOWN。新窗口仍须负责人确认[具体方案](../GATE_A_RELATION_V2_VALIDATION_WINDOW.md)。
