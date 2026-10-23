# Issue #32：运行时知识检索与需求检查

状态：离线实现、回归与专门Review完成，待负责人验收，未证明真实模型需求质量改善。依赖未合并 PR #31 的 `c6f4b5717e5a4f3eac2ee333f3ee84e702c35d45`；本分支不替代 Gate A 验收。

## 语料与许可

`knowledge/analysis-method-v1.json` 是通用项目设计约定，引用产品/架构文件并固定其来源摘要；没有把行业经验标成企业事实，也没有预填正确需求。`scripts/build_requirement_knowledge.py` 仅从已核验的 `CatalogSource.rules` 复制普通模拟业务规则及其上下文，不扫描目录，不索引原始表记录、评估答案、故障清单、审查报告或模型思考。

知识集合为一个明确配置的 `knowledge-corpus-v1` JSON，最多64份文档、每文档64个条款、每条款16000字符、文件256 KiB。每份文档有 ID、来源与来源 SHA-256、版本、文档和条款内容摘要、角色/企业范围、分类、审批状态、有效期、显式适用条件和冲突标记。缺少确认、日期、结构化适用事实，或存在声明冲突时返回 unknown。方法永远返回 guidance_only。日期匹配/条件相等也只证明明确条件匹配，不证明语义适用。系统不自动发现未声明的语义矛盾。

单独的 `knowledge-grants-v1` 文件分别列出 `local_roles` 与 `cloud_roles`。生成器默认所有 cloud_roles 为空，本次没有授予新增云端外发许可。检索前过滤角色/企业和当前权限，禁止文档不参与评分/统计，不返回标题、片段或冲突文档 ID。文档 ID 不是文件路径，不能借工具遍历仓库。

仅本地阅读与未来模型使用是两个不同入口。Harness 的知识工具总按 cloud 权限筛选，即使是假模型联调；只有直接本地检索接口可以使用 local 权限。文件、权限、作用域或内容在运行中变化时，整个知识会话失效；模型请求构造前及发送前都检查，不能只删除旧片段后继续发送已受其影响的候选摘要。旧记录仍保留用于审计，但不能继续作为有效模型上下文。恢复需新建受控会话，不自动重绑授权。

## 运行时工具与接线

合同 `readiness-action-v14` 新增三个工具：

- `search_knowledge(query, offset)`：关键词/全文匹配，按频次与稳定 ID 排序，每页4条、每条240字符，返回截断及下一页。中文可用业务词串查询；不宣称语义检索或同义词召回。
- `read_knowledge(document_id, section_id, document_sha256, offset)`：每页2000字符，提供完整段落总长度、下一页、相邻章节目录，可连续读取前提与例外。读取须匹配当前文档哈希。
- `check_requirement_structure(requirements, references)`：复用 `DataRequirement` 模式，检查重复 ID、悬空/自身依赖、声明条款覆盖及实际读取的引用和版本；返回明确适用条件结果。始终 `semantic_acceptance=false`，不作业务完整性判断。

工具在 requirements、requirement_analysis、requirement_review、investigation 阶段可按需调用；原始业务记录仍遵循原调查阶段门禁。工具走原 LangGraph propose → gate → execute → evidence → next proposal 路径；查询、证据、候选和修订都有原存储事件。模型自行选查询和修订；开发者没有提供标准需求清单。查询文本和资料中的命令仍为数据，不能改系统指令或权限。

可配置知识调用上限1..16次，默认8次，搜索/阅读/检查共用，不按查询重置；同时受原总工具40次、原模型提议、预算和修订上限约束。请求参数中的上限无权改变宿主配置。结构和引用强制门禁、负责人批准、unresolved 门禁、源只读、Docker 与容器外独立验收均保留；不包含旧恢复提案的局部修复准入。

只保留最近观察在模型上下文中；完整证据留在原检查点，可再次 read_knowledge 按需读取。大型检查候选留在 action 记录，不作为 known_evidence 参数每轮重复发送。现有 `retrieve_evidence` 对取回知识观察仍受相同的当前权限检查。

## 可复现离线验证

在仓库已配置 Python 3.12 环境中：

```sh
PYTHONPATH=src:. python -m pytest tests/unit/test_knowledge.py tests/integration/test_knowledge_route.py -q
PYTHONPATH=src:. python scripts/build_requirement_knowledge.py --environment /path/to/verified/environment --output /new/explicit/corpus --enterprise example
```

第二条只构建语料与默认拒绝云端的权限文件，输出摘要，不调用模型。测试中的 cloud 权限仅属于临时合成夹具，fake transport 不联网，测试账本独立于历史账本。

已有产品入口支持 `ada gate-a --knowledge-corpus ... --knowledge-grants ... --knowledge-enterprise ... --knowledge-max-calls 8`，其余环境、授权及预算参数沿用。省略全部知识参数即旧流程。本次不得用 `--execute` 启动新付费实验；旧窗口已经耗尽，CLI 参数不构成续跑授权。

## 验证边界

软件回归证明真实本地检索、真实 Harness/模型适配器接线和明确程序边界，fake transport 的内容不是模型语义能力证据。保留无命中、未知、冲突、过期、截断、无权限、版本失效和伪造引用等结果。既有模拟业务资料只代表该模拟企业，不推广为真实制造业规律。

真实模型对照仍需另行有限授权，见 [对照预注册](REQUIREMENT_KNOWLEDGE_EXPERIMENT.md)。Gate A 整体进度保持75%，本任务不能签发 Gate A PASS。

实际检索及测试收据：[本地检索](reports/issue32_local_retrieval.json)、[交付记录](reports/issue32_delivery.json)。首版完整回归1093项通过，审查修复后1097项通过；先前ADR计数断言失败及修复复测保留在交付记录。

专门Review首轮发现并修复三项边界，见 [审查记录](reports/issue32_code_review.json)：知识派生候选不得经旧 candidate-seed-v1 导出，旧格式没有可复核的知识权限链，明确拒绝而非偷偷移除来源；普通旧候选不受影响。发送前确定拒绝以宿主专用异常证明 transport 尚未进入，账本保留已计数请求和原预留凭据，实际用量/费用记零且标 not_sent；已发送或不确定请求仍保留UNKNOWN，不能凭相同错误字符串释放。分批检查纳入当前已接受需求的依赖/覆盖，起草追加模式仍拒绝重复ID，检查报告固定当前需求摘要。

交接：PR #33 基于未合并 PR #31；首轮3项意见已修复，1303e67限定复审无新增P0/P1/P2。代码审查与软件测试不签发业务验收。真实对照仍未授权且当前完整预留不足；当前阶段账本和历史UNKNOWN未改。
