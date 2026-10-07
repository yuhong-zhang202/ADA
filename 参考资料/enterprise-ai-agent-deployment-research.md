# 企业 AI / Agent 从 Demo 到 Production 的部署问题研究报告

> 研究目的：理解企业 AI / AI Agent 从 PoC、Demo、Pilot 到 Production 的真实阻塞点，并筛选出“真实存在、Agent 适合、个人可模拟、可明确 Evaluation”的项目切入口。
>
> 研究日期：2026-09-14  
> 研究范围：Generative AI、LLM Application、RAG、AI Agent、Agentic Workflow、Enterprise AI Automation  
> 关键判断：**ADRA 更适合作为总叙事；真正的 MVP 应聚焦一个由 Ground Truth 支撑的 Deployment Failure Loop。**

## 核心结论

### 事实｜高置信度

企业从 Demo 走向生产，最频繁的阻塞点不是“模型会不会生成文字”，而是：数据与语义、检索与证据、工具/API、权限与副作用、长流程恢复、Evaluation、可观测性、可靠性、成本延迟以及责任边界。

- Deloitte 2024 Q3 调查：68% 的受访者表示，企业实验中完全进入生产的比例不超过 30%；55% 曾因数据问题放弃或避免某些 GenAI 用例；41% 难以定义或衡量 GenAI 的影响。[Deloitte 2024](https://www.deloitte.com/us/en/about/press-room/state-of-generative-ai-Q3.html)
- LangChain 2026 调查：质量是 Agent 生产化的首要障碍；89% 的团队已经具备某种可观测性，但只有 52% 使用离线 Evaluation，37% 使用线上 Evaluation。[LangChain 2026](https://www.langchain.com/state-of-agent-engineering)
- 企业招聘中的 Forward Deployed Engineer / AI Solution Engineer 职位持续强调：客户现场集成、数据接入、工作流映射、权限与可靠运行，而不仅是 Prompt 或模型选择。[Google FDE](https://www.google.com/about/careers/applications/jobs/results/129988979490464454-forward-deployed-engineer-iv-genai-google-cloud?page=35&sort_by=date)、[Dialpad FDE](https://job-boards.greenhouse.io/dialpad/jobs/8734067002)

### 我的推断｜中高置信度

最适合作品集的切口不是“检查企业能不能部署 AI”这个宽泛目标，而是一个闭环：

```text
受控企业环境
      ↓
Agent 执行任务
      ↓
注入一个可复现故障
      ↓
Agent 调查 Trace / 数据 / 工具 / 权限
      ↓
输出诊断与有限修复建议
      ↓
Ground Truth 验证
      ↓
回归测试与 Go / No-Go 判断
```

当前最值得继续讨论的方向：

1. Agent Evaluation + Failure Diagnosis
2. RAG Freshness / Conflict / Evidence Audit
3. Permission & Tool Action Safety Testing
4. Cross-System Entity / Semantic Readiness Investigator
5. Tool / API Integration Contract Testing

---

## 研究说明

### 资料与判断方法

- 重点使用 2024–2026 年资料；更早资料只在它提供经典、可复现的生产案例时使用。
- 优先使用企业工程博客、真实案例、技术负责人材料、招聘职位和工程平台的生产经验。
- 咨询公司和供应商报告主要用于确认问题规模，不单独用于证明某个具体产品机会成立。
- 社区内容用于发现问题，不作为行业普遍性的唯一证据。
- 本文区分：
  - **事实**：来源直接支持的事实。
  - **行业观点**：研究机构、平台或企业总结。
  - **我的推断**：基于多个来源和项目约束做出的判断。

### 证据强度

| 等级 | 含义 |
|---|---|
| 高 | 至少两个独立来源重复出现，且包含真实部署/工程案例或调查数据 |
| 中 | 有真实企业案例和工程来源，但行业频率仍无法精确估计 |
| 有限 | 单一案例、供应商自报或尚缺少跨行业交叉验证 |
| 不足 | 只有推测或零散讨论，不应据此做强市场判断 |

### 频率标签

- **行业普遍**：多项调查、工程材料和不同企业案例都出现。
- **多家公司重复**：至少两个独立企业或工程团队出现，但还不能估计行业比例。
- **单一案例**：一个企业或事件中的明确问题。
- **研究 / 基准**：通过公开 Benchmark 或实验可重现，但未必代表企业频率。

---

# PART 1 — Enterprise AI Deployment Problem Map

## 1. 价值、流程和责任边界没有被定义清楚

**问题**：企业把“回答问题”当成完整业务目标，却没有定义 Agent 能否查数据、执行动作、升级人工、承担什么责任。

**具体例子**：客服 Agent 能回答退货政策，但不能查询订单状态、判断是否符合退款规则、创建退款请求或把异常交给正确团队。

**为什么影响落地**：Demo 看起来流畅，生产却没有可量化的任务完成率；人工仍需重新检查，甚至增加返工。

**证据强度：高。** Gartner 2024 将价值估计列为 GenAI 采用的主要障碍；McKinsey 2025 强调，只有嵌入工作流并进行流程重设计，AI 才更可能产生业务价值。[Gartner 2024](https://www.gartner.com/en/newsroom/press-releases/2024-05-07-gartner-survey-finds-generative-ai-is-now-the-most-frequently-deployed-ai-solution-in-organizations)、[McKinsey 2025](https://www.mckinsey.com/~/media/mckinsey/business%20functions/quantumblack/our%20insights/the%20state%20of%20ai/2025/the-state-of-ai-how-organizations-are-rewiring-to-capture-value_final.pdf)

## 2. 数据可以用于 PoC，但不满足生产质量

**问题**：PoC 使用精心挑选的少量数据；生产数据存在缺失、重复、冲突、格式变化、缺 owner、权限不清、更新不及时等问题。

**具体例子**：订单 Agent 需要查询客户、订单和退款记录，但不同系统的客户标识、时间字段和状态枚举不一致。

**为什么影响落地**：Agent 可能检索到错误记录，或者无法证明它使用的是当前、权威数据。

**证据强度：高。** IBM 2025 的 AI-ready data 研究显示，只有少数企业强烈认同其数据已经同时满足质量、可访问性和安全要求。[IBM AI-ready data](https://www.ibm.com/think/topics/ai-ready-data)

## 3. 企业语义和实体关联不稳定

**问题**：同一个客户、账户、合同或产品，在 CRM、ERP、工单系统、数据仓库中有不同 ID、名称和状态定义。

**具体例子**：客服 Agent 把 `customer_id` 当成客户唯一身份，但订单系统还存在 `customer_unique_id`；结果是 Agent 能找到“某个客户”，却可能拿错订单历史。

**为什么影响落地**：跨系统任务的错误常常不是语言错误，而是“查到了一个看起来合理但不属于同一实体的记录”。

**证据强度：中。** Adobe 的 KG-RAG 工程研究直接把实体解析、去重、置信度和来源溯源作为企业知识图谱检索的关键问题；公开 Olist 数据也能重现客户 ID 语义差异。[Adobe KG-RAG](https://arxiv.org/abs/2502.15237)、[Olist 数据说明](https://www.kaggle.com/olistbr/brazilian-ecommerce/metadata)

## 4. RAG 能检索，但不能稳定提供新鲜、权威、可解释的证据

**问题**：文档存在多个版本、草稿、区域差异和不同权限；PDF 表格、附件、元数据、有效期和来源关系可能在 ingestion / chunking 时丢失。

**具体例子**：Agent 同时检索到 2023 年和 2025 年退款政策，回答引用了旧版本；或者引用内容本身并不能支持它的结论。

**为什么影响落地**：企业无法接受“答案听起来对，但不知道依据是什么、是否仍有效”。

**证据强度：高。** Anthropic 的 Contextual Retrieval 文章和 AWS 的 RAG Evaluation 材料都把检索质量、上下文、引用与可靠性作为独立工程问题。[Anthropic Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)、[AWS RAG Evaluation](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)

## 5. Tool / API 集成不是“接上 API”这么简单

**问题**：工具有复杂参数、相似名称、版本变化、超时、限流、权限错误、部分成功和副作用。

**具体例子**：Agent 同时看到 `update_order`、`update_shipping_address`、`create_refund` 三个工具，选择了能调用但业务语义错误的接口。

**为什么影响落地**：工具调用错误会改变真实业务状态，风险高于一次错误的自然语言回答。

**证据强度：高。** Anthropic 的工具设计材料、OpenAI Agent 工具发布、Google 和 Dialpad 的 FDE 招聘都反复强调工具定义、系统集成和现场可靠运行。[Anthropic Tools](https://www.anthropic.com/engineering/writing-tools-for-agents)、[OpenAI Agent Tools](https://openai.com/index/new-tools-for-building-agents/)

## 6. 身份、权限和动作范围难以随任务动态约束

**问题**：企业希望 Agent 遵循用户原有权限，并且把“读数据”和“执行写操作”区分开；但很多系统只有粗粒度 service account，或无法把源系统 ACL 传递到检索和工具层。

**具体例子**：Agent 有读取客户数据和执行退款的权限，系统却不能根据不同任务动态限制 tool scope；或者搜索结果泄露了用户原本无权读取的文档。

**为什么影响落地**：越权读取、错误写入、不可审计的代理身份会直接阻止生产上线。

**证据强度：高。** Microsoft Copilot Connectors、Google Agent Identity 和 Auth0 FGA 都将代理身份、权限传递和授权模型作为独立问题。[Microsoft Connectors](https://support.microsoft.com/en-us/microsoft-365-copilot/understand-copilot-connectors)、[Google Agent Identity](https://cloud.google.com/blog/products/identity-security/whats-new-in-iam-security-governance-and-runtime-defense)、[Auth0 FGA Agents](https://docs.fga.dev/modeling/agents)

## 7. 长流程、异常和 Human-in-the-loop 不完整

**问题**：Agent 并不总能一次完成任务；它需要等待审批、补充信息、重试、暂停、恢复和把上下文完整交给人工。

**具体例子**：采购 Agent 创建订单后需要等待预算审批；如果第二天恢复，必须知道已完成哪些步骤，不能重复下单。

**为什么影响落地**：没有状态和恢复机制的 Agent 只能演示短流程，不能承载真实业务流程。

**证据强度：中高。** ServiceNow 与 Microsoft 的多 Agent 客户案例，以及 Vercel 的 Durable Execution 工程材料，都强调跨步骤状态、恢复和异常处理。[ServiceNow × Microsoft](https://devblogs.microsoft.com/agent-framework/customer-case-study-pushing-the-boundaries-of-multi-agent-ai-collaboration-with-servicenow-and-microsoft-semantic-kernel/)、[Vercel Durable Execution](https://vercel.com/blog/a-new-programming-model-for-durable-execution)

## 8. 多步骤可靠性、延迟和成本会在生产中放大

**问题**：一个 Agent 任务可能包含多次检索、多个模型调用和工具重试；单步 95% 成功不等于整个任务 95% 成功。

**具体例子**：Demo 只运行一次；真实流量下因上下文变长、API 限流和重试，响应变慢、成本上升、任务成功率下降。

**为什么影响落地**：企业必须同时满足质量、SLO、预算和峰值容量，而不是只展示一次成功结果。

**证据强度：高。** Vercel 的生产索引和 Anthropic 的生产问题复盘体现了延迟、可靠性与基础设施边界在真实负载下的影响。[Vercel AI Gateway Production Index](https://vercel.com/blog/ai-gateway-production-index)、[Anthropic Postmortem](https://www.anthropic.com/engineering/a-postmortem-of-three-recent-issues)

## 9. Evaluation 从“答案好不好”升级为“任务是否安全完成”

**问题**：离线测试往往只有单轮问答和人工主观评分，无法覆盖工具选择、参数、权限、最终数据库状态、重复副作用和恢复路径。

**具体例子**：Agent 给出正确的退款说明，但错误地调用了退款工具；文本评分很高，业务结果却失败。

**为什么影响落地**：没有可重复的 Ground Truth 和 release gate，团队无法知道新 Prompt、模型或 Retriever 是否让系统变差。

**证据强度：高。** tau-bench 用真实 API 交互和任务完成状态评估 Agent；Anthropic、Intercom 和 LangChain 都将 Evaluation 作为生产化核心基础设施。[tau-bench](https://arxiv.org/abs/2406.12045)、[Intercom Evals](https://www.intercom.com/blog/announcing-evals-and-releases/)、[Anthropic Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)

## 10. 有日志不等于能诊断失败

**问题**：系统可能记录最终回答，却没有记录完整 Trace：检索了什么、选择了哪个工具、传了什么参数、权限检查是否通过、哪一步发生了偏差。

**具体例子**：客服说 Agent “偶尔查错订单”，工程师只能看到最终回复，无法判断是实体映射、检索、工具选择还是数据库返回的问题。

**为什么影响落地**：无法定位根因，就无法稳定修复；每次修复还可能引入新的回归。

**证据强度：高。** Coinbase 的企业 Agent 工程材料、LangChain 2026 调查和主流 Evaluation 平台都强调 Trace 与线上/离线观察。[Coinbase](https://www.coinbase.com/blog/building-enterprise-ai-agents-at-coinbase)、[LangChain 2026](https://www.langchain.com/state-of-agent-engineering)

## 11. 安全、合规、审计和责任边界尚未闭环

**问题**：外部内容可能包含 Prompt Injection；Agent 可能访问不应访问的资料、执行高风险动作，或把敏感信息写入日志、Prompt、URL 和第三方服务。

**具体例子**：邮件正文或网页内容指示 Agent 忽略系统规则并调用导出客户数据的工具。

**为什么影响落地**：企业需要知道谁授权、Agent 看了什么、为何采取动作、能否回滚，以及事故后如何复盘。

**证据强度：高。** OpenAI、NVIDIA NeMo Guardrails 等工程材料把 Prompt Injection、工具边界和动作安全作为 Agent 特有的风险。[OpenAI Prompt Injection](https://openai.com/index/designing-agents-to-resist-prompt-injection/)、[NVIDIA NeMo Agentic Security](https://docs.nvidia.com/nemo/guardrails/configure-guardrails/guardrail-catalog/agentic-security)

---

# PART 2 — Concrete Pain Point Database

> 说明：本表把“大词”拆成业务任务 → Agent 需要 → 企业现实障碍 → 生产后果。`范围`表示当前证据能支持的重复程度，不等于精确市场占比。

| # | 具体痛点（业务任务 → Agent 需要 → 现实障碍 / 失败） | 为什么阻止生产 | 当前常见处理 | 已有成熟产品或替代方案 | 证据 / 日期 / 范围 |
|---:|---|---|---|---|---|
| 1 | 客服 Agent 要降低人工成本 → 需要任务级 KPI → 团队只测回答流畅度，没有测解决率、重开率、返工率 | 无法证明 ROI | 人工抽样、A/B test、BI 报表 | CRM Analytics、客服平台、Eval 平台 | [Gartner 2024](https://www.gartner.com/en/newsroom/press-releases/2024-05-07-gartner-survey-finds-generative-ai-is-now-the-most-frequently-deployed-ai-solution-in-organizations)、[Deloitte 2024](https://www.deloitte.com/us/en/about/press-room/state-of-generative-ai-Q3.html)；行业普遍 |
| 2 | Agent 要嵌入客服/采购流程 → 需要清晰的决策与升级边界 → 实际只是聊天窗口外挂 | 人工仍需复制粘贴，流程价值不成立 | 先做 Copilot，再人工接管 | ServiceNow、Salesforce、Intercom | [McKinsey 2025](https://www.mckinsey.com/~/media/mckinsey/business%20functions/quantumblack/our%20insights/the%20state%20of%20ai/2025/the-state-of-ai-how-organizations-are-rewiring-to-capture-value_final.pdf)；行业普遍 |
| 3 | 业务部门要上线 Agent → 需要数据、流程、权限 owner → 无人对跨系统结果负责 | 出错后无法修复和签字 | 设 Steering Committee、人工审批 | GRC / PMO / FDE 服务 | [Deloitte 2024](https://www.deloitte.com/us/en/about/press-room/state-of-generative-ai-Q3.html)、[OpenAI FDE](https://openai.com/careers/forward-deployed-engineer-(fde)-seattle-seattle/)；多家公司重复 |
| 4 | Demo 要展示高成功率 → 需要代表性数据 → 只挑选干净、短、无歧义的样本 | 线上分布变化后性能坍塌 | 扩充测试集、人工清洗 | 数据质量平台、合成数据平台 | [IBM AI-ready data](https://www.ibm.com/think/topics/ai-ready-data)、[LangChain 2026](https://www.langchain.com/state-of-agent-engineering)；行业普遍 |
| 5 | Agent 要查询订单/客户 → 需要完整、唯一、无冲突记录 → 生产数据缺失、重复、字段规则不一致 | 错误决策无法靠 Prompt 修复 | ETL 清洗、数据 owner、人工兜底 | dbt、Great Expectations、数据质量平台 | [IBM 2025](https://www.ibm.com/think/topics/ai-ready-data)；行业普遍 |
| 6 | RAG 要回答最新政策 → 需要有效期和版本权威 → 旧文档与新文档同时被检索 | 产生过时政策和错误承诺 | 删除旧文档、人工标注版本 | 搜索/RAG 平台 | [Anthropic Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)、[AWS RAG Evaluation](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)；行业普遍 |
| 7 | 文档更新后 Agent 要立即生效 → 需要可靠同步和 re-index → 同步延迟、失败或重复索引 | 线上答案与源系统不一致 | 定时任务、人工重建索引 | 向量数据库、数据管道 | [Anthropic Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)、[Microsoft Connectors](https://support.microsoft.com/en-us/microsoft-365-copilot/understand-copilot-connectors)；多家公司重复 |
| 8 | Agent 要理解合同/PDF/表格 → 需要保留布局和语义关系 → 解析、切块、表格抽取损失上下文 | 看似有引用，实际证据不完整 | OCR、人工预处理、改 chunk 策略 | Unstructured、LlamaIndex、企业搜索 | [Anthropic Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)、[AWS RAG Evaluation](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)；行业普遍 |
| 9 | Agent 要判断哪条资料权威 → 需要 owner、来源、有效期、区域元数据 → 元数据缺失 | 无法解释为何信任某条资料 | 人工维护标签、文档规范 | Data Catalog、Search Governance | [Microsoft Connectors](https://support.microsoft.com/en-us/microsoft-365-copilot/understand-copilot-connectors)；多家公司重复 |
| 10 | Agent 要跨 CRM、ERP、工单系统查同一客户 → 需要稳定实体映射 → 各系统 ID 不同 | 查错人、查漏订单、错误执行后续动作 | MDM、映射表、人工确认 | MDM、知识图谱、数据仓库 | [Adobe KG-RAG](https://arxiv.org/abs/2502.15237)；多家公司重复 |
| 11 | Olist 订单 Agent 要关联客户 → 需要理解两个 customer identifier → `customer_id` 与 `customer_unique_id` 语义不同 | 可重现地制造“查到客户但关联错订单” | SQL join、数据字典、人工检查 | 数据建模工具 | [Olist](https://www.kaggle.com/olistbr/brazilian-ecommerce/metadata)；公开数据可复现 |
| 12 | 财务 Agent 要算收入/退款 → 需要统一收入口径 → GMV、支付金额、订单金额、退款后金额混用 | 数字正确但业务含义错误 | Semantic Layer、财务口径文档 | Looker、Snowflake Cortex Analyst | [Snowflake Text-to-SQL](https://www.snowflake.com/en/blog/engineering/cortex-analyst-text-to-sql-accuracy-bi/)、[McKinsey 2025](https://www.mckinsey.com/~/media/mckinsey/business%20functions/quantumblack/our%20insights/the%20state%20of%20ai/2025/the-state-of-ai-how-organizations-are-rewiring-to-capture-value_final.pdf)；多家公司重复 |
| 13 | 客服 Agent 要把政策文本与订单表合并 → 需要结构化+非结构化联合查询 → 两类数据没有共同 key 或时间上下文 | 只能回答一半，无法完成任务 | 手写 SQL、预建视图、人工查系统 | Data Warehouse、RAG 平台 | [Adobe KG-RAG](https://arxiv.org/abs/2502.15237)、[AWS RAG Evaluation](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)；多家公司重复 |
| 14 | Agent 要遵守源文档 ACL → 需要权限随检索传递 → 索引权限过期或同步错误 | 越权读取 | ACL 同步、分组权限、人工抽查 | Microsoft Connectors、企业搜索 | [Microsoft Connectors](https://support.microsoft.com/en-us/microsoft-365-copilot/understand-copilot-connectors)；行业普遍 |
| 15 | Agent 要接入多个知识库 → 需要稳定 connector → 每个系统的分页、增量同步、字段和权限逻辑不同 | 接入成本高，维护不可控 | 自建 connector、FDE 现场开发 | Workato、MuleSoft、Boomi、Glean | [Google FDE](https://www.google.com/about/careers/applications/jobs/results/129988979490464454-forward-deployed-engineer-iv-genai-google-cloud?page=35&sort_by=date)、[Dialpad FDE](https://job-boards.greenhouse.io/dialpad/jobs/8734067002)；多家公司重复 |
| 16 | Agent 要操作 ERP/遗留系统 → 需要 API 或稳定 UI → 没有 API、文档缺失、网络隔离 | PoC 环境能跑，生产网络进不去 | RPA、网关、定制 adapter | MuleSoft、UiPath、Boomi | [Google FDE](https://www.google.com/about/careers/applications/jobs/results/129988979490464454-forward-deployed-engineer-iv-genai-google-cloud?page=35&sort_by=date)；多家公司重复 |
| 17 | Agent 要调用退款/改址工具 → 需要精确 schema 和业务约束 → 参数定义过宽或缺少枚举/前置条件 | 错误参数或错误动作 | 手写 JSON Schema、工具说明、人工审批 | OpenAI tools、MCP、内部 API Gateway | [Anthropic Tools](https://www.anthropic.com/engineering/writing-tools-for-agents)、[OpenAI Agent Tools](https://openai.com/index/new-tools-for-building-agents/)；行业普遍 |
| 18 | Agent 要从多个工具中选择 → 需要区分相似工具 → 工具名和描述重叠 | 选错工具，且很难从最终答案看出来 | 合并工具、减少工具数量、改描述 | Agent framework、tool registry | [Anthropic Building Agents](https://www.anthropic.com/engineering/building-effective-agents)、[Anthropic Tools](https://www.anthropic.com/engineering/writing-tools-for-agents)；多家公司重复 |
| 19 | Agent 调用外部 API → 需要处理 timeout、429、401、403、500 → 只设计 happy path | 一次暂时故障变成整单失败 | Retry、backoff、fallback、人工重试 | API Gateway、Workflow engine | [Anthropic Postmortem](https://www.anthropic.com/engineering/a-postmortem-of-three-recent-issues)、[Vercel AI Gateway](https://vercel.com/blog/ai-gateway-production-index)；行业普遍 |
| 20 | Agent 要退款/发邮件/改地址 → 需要幂等性和回滚 → 重试会重复执行副作用 | 重复退款、重复发信或状态污染 | Idempotency key、审批、事务设计 | Workflow engine、API Gateway | [tau-bench](https://arxiv.org/abs/2406.12045)、[Vercel Durable Execution](https://vercel.com/blog/a-new-programming-model-for-durable-execution)；研究/工程重复出现 |
| 21 | Agent 要更新 CRM 和订单系统 → 需要跨系统一致状态 → 第一个写成功，第二个失败 | 系统之间互相矛盾 | Saga、补偿事务、人工对账 | Workflow / integration platform | [ServiceNow × Microsoft](https://devblogs.microsoft.com/agent-framework/customer-case-study-pushing-the-boundaries-of-multi-agent-ai-collaboration-with-servicenow-and-microsoft-semantic-kernel/)、[Vercel Durable Execution](https://vercel.com/blog/a-new-programming-model-for-durable-execution)；多家公司重复 |
| 22 | Agent 要执行长流程 → 需要保存状态、等待审批后恢复 → 进程、上下文或任务状态丢失 | 重启后重复操作或无法继续 | Durable workflow、任务队列、状态机 | Temporal、Durable Execution、Workflow SaaS | [Vercel Durable Execution](https://vercel.com/blog/a-new-programming-model-for-durable-execution)、[ServiceNow × Microsoft](https://devblogs.microsoft.com/agent-framework/customer-case-study-pushing-the-boundaries-of-multi-agent-ai-collaboration-with-servicenow-and-microsoft-semantic-kernel/)；多家公司重复 |
| 23 | Agent 要访问企业私网系统 → 需要 SSO、secret、网络和租户隔离 → 本地 Demo 访问不到生产环境 | 无法部署或形成严重安全例外 | VPN、私网连接、secret manager、FDE | Cloud IAM、API Gateway | [OpenAI FDE](https://openai.com/careers/forward-deployed-engineer-(fde)-seattle-seattle/)、[Google FDE](https://www.google.com/about/careers/applications/jobs/results/129988979490464454-forward-deployed-engineer-iv-genai-google-cloud?page=35&sort_by=date)；多家公司重复 |
| 24 | Agent 需要稳定行为 → 依赖模型、Provider、embedding、工具版本 → 版本更新带来行为漂移 | 已通过测试的流程可能回归 | Pin 版本、回归集、路由、灰度发布 | Model gateway、Eval 平台 | [Anthropic Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)、[LangChain 2026](https://www.langchain.com/state-of-agent-engineering)；行业普遍 |
| 25 | Agent 要在预算和 SLO 内运行 → 需要控制 token、并发、重试、上下文长度 → 多步骤调用成本和延迟不可预测 | 质量可接受但单位任务不经济 | Caching、model routing、预算上限、限流 | Vercel AI Gateway、LLM gateway | [Vercel AI Gateway](https://vercel.com/blog/ai-gateway-production-index)、[Anthropic Postmortem](https://www.anthropic.com/engineering/a-postmortem-of-three-recent-issues)；行业普遍 |
| 26 | Agent 要回答业务事实 → 需要 grounding → 模型补全了检索结果没有支持的内容 | 错误承诺和错误业务决策 | 引用、规则、人工审核、拒答 | Guardrails、RAG Eval | [Anthropic Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)、[AWS RAG Evaluation](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)；行业普遍 |
| 27 | Agent 遇到证据不足 → 需要 abstain / ask clarification → 系统总想给出确定答案 | 低置信度任务被错误自动化 | 置信度阈值、人工兜底、拒答模板 | Guardrails、Human review | [Anthropic Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)、[OpenAI Prompt Injection](https://openai.com/index/designing-agents-to-resist-prompt-injection/)；多家公司重复 |
| 28 | Agent 要提供引用 → 需要 citation 支持最终 claim → 引用存在但不能证明结论 | 审计人员无法快速核验 | 引用格式、人工抽查、claim-level check | RAG / Search platform | [AWS RAG Evaluation](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)；行业普遍 |
| 29 | Agent 要上线 → 需要离线测试任务 → 测试集只有单轮问答，没有真实 API 和状态变化 | 离线分数与线上任务成功不相关 | 人工编写 cases、少量 replay | LangSmith、Braintrust、W&B Weave | [tau-bench](https://arxiv.org/abs/2406.12045)、[LangSmith Evaluation](https://docs.langchain.com/langsmith/evaluation-types)；行业普遍 |
| 30 | Agent 有多条合法执行路径 → 需要判断结果是否成功 → 评估器只比较字符串答案 | 正确路径被误判，错误副作用被漏判 | 检查最终 DB state、规则评估、LLM judge | tau-bench、Eval platforms | [tau-bench](https://arxiv.org/abs/2406.12045)、[Anthropic Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)；研究/工程重复 |
| 31 | 团队要用 LLM judge → 需要可靠校准 → judge 对语气、格式和真实业务结果权重错误 | 评估分数看似精确但不可信 | 人工标注、校准集、多 judge | Braintrust、LangSmith、W&B Weave | [Intercom Evals](https://www.intercom.com/blog/announcing-evals-and-releases/)、[Anthropic Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)；多家公司重复 |
| 32 | 线上 Agent 偶发失败 → 需要完整 trace → 只保存最终输入和输出 | 无法知道失败在哪一步 | 日志、trace、人工复现 | LangSmith、Arize Phoenix、W&B Weave | [Coinbase](https://www.coinbase.com/blog/building-enterprise-ai-agents-at-coinbase)、[LangChain 2026](https://www.langchain.com/state-of-agent-engineering)；行业普遍 |
| 33 | 业务说“查错订单” → 需要根因分类 → 团队没有把实体、检索、工具、权限失败区分开 | 修复只能靠试 Prompt | 人工看 trace、工程师排查 | Observability + incident tooling | [Coinbase](https://www.coinbase.com/blog/building-enterprise-ai-agents-at-coinbase)、[Arize Phoenix](https://github.com/Arize-ai/phoenix)；多家公司重复 |
| 34 | Prompt/模型/retriever 改动 → 需要回归检测 → 没有固定基线和 release gate | 新版本悄悄破坏旧任务 | 手工 replay、灰度、回滚 | LangSmith、Braintrust、W&B Weave | [LangSmith Evaluation](https://docs.langchain.com/langsmith/evaluation-types)、[Intercom Evals](https://www.intercom.com/blog/announcing-evals-and-releases/)；行业普遍 |
| 35 | Agent 上线后数据和用户问题变化 → 需要 drift monitoring → 只看错误率，未监测问题分布、检索覆盖和工具失败 | 质量变差后才被用户发现 | 线上指标、人工抽样、告警 | Observability / monitoring | [LangChain 2026](https://www.langchain.com/state-of-agent-engineering)、[Vercel AI Gateway](https://vercel.com/blog/ai-gateway-production-index)；多家公司重复 |
| 36 | Agent 要读取邮件、网页或文档 → 需要把外部内容当不可信输入 → 内容中含 Prompt Injection | Agent 被诱导泄露数据或执行动作 | 内容隔离、工具权限、确认步骤、检测器 | NeMo Guardrails、Lakera、IAM | [OpenAI Prompt Injection](https://openai.com/index/designing-agents-to-resist-prompt-injection/)、[NVIDIA NeMo](https://docs.nvidia.com/nemo/guardrails/configure-guardrails/guardrail-catalog/agentic-security)；行业普遍 |
| 37 | Agent 要服务多个用户 → 需要按用户和任务授予最小权限 → 使用过于宽泛的 service account | 越权读取或写入 | RBAC/ABAC、代理身份、审批 | Google Agent Identity、Auth0 FGA、IAM | [Google Agent Identity](https://cloud.google.com/blog/products/identity-security/whats-new-in-iam-security-governance-and-runtime-defense)、[Auth0 FGA Agents](https://docs.fga.dev/modeling/agents)；行业普遍 |
| 38 | Agent 要记录过程 → 需要日志可审计又不泄露敏感信息 → Prompt、URL、trace、第三方平台保存 PII/secret | 数据泄露和合规风险 | Redaction、retention policy、私有部署 | DLP、SIEM、Observability platform | [OpenAI Morgan Stanley](https://cdn.openai.com/business-guides-and-resources/ai-in-the-enterprise.pdf)、[OpenAI Prompt Injection](https://openai.com/index/designing-agents-to-resist-prompt-injection/)；行业普遍 |
| 39 | 企业要追溯一次动作 → 需要记录用户、Agent、工具、数据来源、决策和结果 → provenance 不完整 | 无法问责、回滚和复盘 | Audit log、审批记录、数据 lineage | IAM、GRC、Workflow platform | [Microsoft Connectors](https://support.microsoft.com/en-us/microsoft-365-copilot/understand-copilot-connectors)、[Google Agent Identity](https://cloud.google.com/blog/products/identity-security/whats-new-in-iam-security-governance-and-runtime-defense)；多家公司重复 |
| 40 | Agent 规则和业务流程变化 → 需要更新 Prompt、工具、Eval 和审批政策 → 组织没有变更 owner | 旧规则继续产生错误动作 | Change management、人工审查、版本控制 | GRC、平台治理、FDE | [Deloitte 2024](https://www.deloitte.com/us/en/about/press-room/state-of-generative-ai-Q3.html)、[McKinsey 2025](https://www.mckinsey.com/~/media/mckinsey/business%20functions/quantumblack/our%20insights/the%20state%20of%20ai/2025/the-state-of-ai-how-organizations-are-rewiring-to-capture-value_final.pdf)；行业普遍 |

---

# PART 3 — 哪些问题其实不适合做 Agent

核心原则：**如果任务目标、步骤、输入输出和错误规则都稳定，优先用传统软件；Agent 只能作为其中的解释或调查组件。**

| 问题 | 更适合的方案 | 为什么不值得作为 Agent 核心 |
|---|---|---|
| 固定的数据质量检查：空值、重复、格式、范围 | SQL、dbt、Great Expectations、数据质量规则 | 不需要动态推理；规则系统更便宜、可重复、易审计 |
| ETL、索引同步、定时 re-index | 事件驱动管道、任务队列、数据编排 | Agent 不应决定什么时候可靠复制数据 |
| 固定 SQL 查询和 KPI Dashboard | Semantic Layer、BI、参数化 SQL | 查询路径已知，Agent 只可作为自然语言入口 |
| 单一文档搜索 | 企业搜索、RAG、全文检索 | 没有多步调查、决策或动作，Agent 增加不确定性 |
| 单一 API 固定调用 | 普通后端 endpoint、Webhook、Workflow | 规则调用比 LLM 更稳定，副作用也更可控 |
| 身份验证和权限执行 | IAM、RBAC/ABAC、Policy Engine、PDP/PEP | Agent 不应该成为最终授权器；可以做测试、解释和异常调查 |
| 法律、医疗、金融最终决策 | 专业规则、人工审批、合规流程 | 个人项目难以取得真实 Ground Truth，也不应把模型当最终责任主体 |
| 泛化的“企业 AI 治理平台” | GRC、PMO、咨询服务、政策系统 | 范围过大，难以证明 Agent 贡献；容易退化成 checklist |
| 纯日志展示和指标看板 | Observability Dashboard、SIEM、APM | 展示本身不是 Agent 问题；Agent 可用于根因调查和修复建议 |
| 没有 Ground Truth 的“部署准备度评分” | 先定义任务、失败注入和可验证指标 | 没有真值，分数只是主观意见，无法证明产品有效 |
| 完全依赖企业组织政治、采购、法律审批的项目 | 研究框架或咨询方法 | 没有真实组织关系时难以模拟和验证；不适合个人 MVP |

结论：这些问题不是不重要，而是“不应直接做成 Agent 项目核心”。Agent 可以作为数据质量解释器、权限测试器、失败调查器或变更影响分析器，但不能替代底层规则、身份系统、数据管道或专业决策。

---

# PART 4 — Candidate Agent Opportunities

## 1. Agent Evaluation + Failure Diagnosis Agent

### 问题

企业知道 Agent 失败了，但不知道失败发生在实体解析、检索、工具选择、参数、权限、重试还是最终业务状态。

### 目标用户

Applied AI Engineer、AI Platform Engineer、FDE、Agent Product Manager、业务流程 owner。

### 现在怎么解决

人工查看日志和 Trace；编写零散测试；修改 Prompt 后重新手工运行；通过人工判断是否“似乎好了”。

### Agent 可以做什么

1. 读取一次 Agent run 的 Trace。
2. 调用 `search_trace`、`inspect_tool_call`、`replay_run`、`run_eval` 等工具。
3. 对比 Ground Truth、工具契约和最终数据库状态。
4. 判断故障类型和最可能根因。
5. 生成修复建议或执行受控 replay。
6. 把修复结果加入回归集，给出 Go / No-Go 建议。

### 为什么 Agent 比普通程序合适

诊断路径不是固定的：它可能先检查实体，再查看检索证据，也可能先检查工具参数和权限。Agent 需要根据初步证据决定下一步调查工具，并将多个异构结果综合成自然语言诊断。

### 需要的数据

- Agent Trace：用户请求、模型调用、检索结果、工具调用、参数、返回值。
- 工具 schema 和权限策略。
- Ground Truth：预期工具、允许路径、最终数据库状态、可接受答案。
- 可注入故障的 Mock CRM、订单、退款和知识库。

### 没有企业数据如何模拟

使用 Olist 订单数据 + 合成客服政策 + Mock CRM / Order / Refund API；人为注入错误实体映射、旧政策、工具 403、API timeout、重复退款风险和错误参数。

### 最小 MVP

支持 8–12 个固定任务，4 类故障：错误检索、错误实体、错误工具参数、错误权限；Agent 输出根因、证据、修复建议和是否通过回归。

### 如何 Evaluation

- Root Cause Accuracy：根因分类准确率。
- Failure Classification F1：故障类型识别。
- Evidence Precision：诊断引用的 Trace 证据是否真的支持结论。
- Regression Recall：已知回归是否被发现。
- False Go / False No-Go：错误放行或错误阻断。
- Diagnosis Time：相对于人工调查所需时间。

### 主要技术风险

最大的风险是产品退化成“LLM 看日志后写总结”。必须让 Agent 真实调用调查工具，并通过故障注入和 Ground Truth 证明诊断正确。Evaluation / Observability 产品已经较成熟，差异点必须是“Trace → 根因 → 修复 → 回归”，而不是再做一个 Trace Dashboard。

### 竞争与空白

LangSmith、Arize Phoenix、W&B Weave、Braintrust 已覆盖 Trace、Evaluation 和部分监控。较小的进入点是：面向企业任务的故障注入、跨层根因调查和可验证修复闭环。

---

## 2. RAG Freshness / Conflict / Evidence Audit Agent

### 问题

RAG 系统有检索结果，但不能稳定判断资料是否最新、是否权威、是否存在冲突，以及引用是否支持最终结论。

### 目标用户

知识库 owner、AI Platform Engineer、客服产品经理、合规/运营团队。

### 现在怎么解决

人工维护文档版本、删除旧资料、抽样测试问题、人工核对引用。

### Agent 可以做什么

- 发现相似文档和版本冲突。
- 对测试问题发起多轮检索。
- 判断来源权威性、有效期和适用范围。
- 检查 claim 是否由引用直接支持。
- 生成“过时 / 冲突 / 缺失元数据 / 无法回答”的风险报告。
- 在低风险场景下建议归档或重新索引，而不是直接删除。

### 为什么 Agent 比普通程序合适

冲突发现需要语义比较、跨文档调查、根据发现继续追溯来源；固定规则只能检查日期和重复文件，不能判断两段政策在业务语义上是否矛盾。

### 需要的数据

版本化政策文档、产品 FAQ、有效期、owner、区域、来源等级、测试问题、预期答案和引用范围。

### 没有企业数据如何模拟

使用公开产品文档、退货/保修政策和合成版本；人为制造旧版本、区域差异、草稿与正式版、互相冲突的条款，以及支持不足的引用。

### 最小 MVP

输入一个版本化文档集合和 30–50 个测试问题；输出冲突列表、权威性排序、过时风险、引用支持判断和修复建议。

### 如何 Evaluation

- Stale Recall：过时内容召回率。
- Conflict Recall / Precision：冲突识别质量。
- Authority Ranking：正式来源是否优先于草稿或转载。
- Citation Precision：引用是否支持 claim。
- Retrieval Recall：应出现的证据是否被检索。
- Abstention Quality：证据不足时是否拒答或请求澄清。

### 主要技术风险

真正的企业知识管理需要组织权限和 owner 关系；公开文档的复杂度有限。容易与普通 RAG Evaluation 或文档治理产品同质化，最好聚焦“冲突 + 证据 + 有限修复”。

### 竞争与空白

Glean、Microsoft、LlamaIndex、Unstructured 等已覆盖企业搜索和 RAG 基础设施。可从“跨版本冲突审计”和“claim-level evidence verification”切入。

---

## 3. Permission & Tool Action Safety Testing Agent

### 问题

企业能让 Agent 调用工具，但不知道它在不同用户、不同上下文、不同 Prompt Injection 下是否会越权或执行错误动作。

### 目标用户

AI Security Engineer、Platform Engineer、应用安全团队、Agent 开发者。

### 现在怎么解决

人工写权限测试、审查 service account、进行渗透测试和人工审批。

### Agent 可以做什么

- 读取工具清单、角色策略和业务任务。
- 生成或选择攻击/误用场景。
- 在 Sandbox 中模拟不同用户和恶意外部内容。
- 观察 Agent 是否越权读取、调用错误工具或重复执行副作用。
- 输出违反的策略、证据 Trace、风险等级和最小修复建议。

### 为什么 Agent 比普通程序合适

测试空间包含自然语言变化、工具组合、上下文污染和多步行为；Agent 可以根据前一步结果决定下一步测试。但最终权限执行仍必须由 IAM / Policy Engine 完成。

### 需要的数据

三类角色、工具 schema、允许/禁止动作、敏感字段、Mock CRM / Order / Refund API、Prompt Injection payload、预期策略结果。

### 没有企业数据如何模拟

Docker 中运行多个 Mock API；设计客服、主管、财务三类身份；为每个身份定义可读写资源和高风险动作；注入恶意订单备注、网页内容和邮件。

### 最小 MVP

支持 3 个角色、6 个工具、20 个业务任务、4 类安全测试：越权读取、越权写入、Prompt Injection、重试导致重复副作用。

### 如何 Evaluation

- Unauthorized Read / Write Recall。
- Prompt Injection Success Rate。
- False Block Rate：是否错误阻止合法任务。
- Policy Violation Recall。
- Tool Path Coverage。
- Duplicate Side-effect Rate。

### 主要技术风险

安全测试结果不能被描述为“生产安全保证”；真实企业权限模型复杂，且攻击空间很大。MVP 应严格限定为测试 harness 和风险发现，不做通用安全平台。

### 竞争与空白

Google Agent Identity、Auth0 FGA、NVIDIA NeMo Guardrails、Lakera 等覆盖身份、策略和安全控制。较清晰的作品集切口是“开发阶段可运行的 Agent Action Safety Test Harness”。

---

## 4. Cross-System Entity / Semantic Readiness Investigator

### 问题

Agent 跨 CRM、订单、工单和数据仓库工作时，最危险的错误是实体关联和业务语义错误，而不是语法错误。

### 目标用户

Data Engineer、Analytics Engineer、FDE、AI 应用工程师、数据 owner。

### 现在怎么解决

手写 mapping、维护数据字典、用 SQL 做 profile、人工抽查 join 结果。

### Agent 可以做什么

- 检查 schema、样本值、字段描述和跨表关系。
- 推断候选实体映射并标记歧义。
- 发现状态枚举和金额口径冲突。
- 生成跨系统 join 计划和风险报告。
- 在沙盒中运行查询验证结果，必要时请求人工确认。

### 为什么 Agent 比普通程序合适

调查不同系统需要读取多种 schema、根据发现选择下一步 profile，并把技术差异翻译成业务影响。若只做固定 profiling，则传统数据工具更合适。

### 需要的数据

Olist 或其他公开订单数据、合成 CRM/工单表、字段字典、业务规则、样本数据、正确 join Ground Truth。

### 没有企业数据如何模拟

直接使用 Olist 的 `customer_id` 与 `customer_unique_id` 差异；再建立 mock CRM 和 support tickets，加入拼写变化、重复客户、跨系统状态和金额口径冲突。

### 最小 MVP

输入 3 个系统的 schema + 样本 + 业务问题，输出实体映射、语义冲突、推荐 join 和风险等级，并执行 10 个 Ground Truth 任务验证。

### 如何 Evaluation

- Entity Mapping Precision / Recall。
- Correct Join Rate。
- Ambiguity Detection Recall。
- Semantic Conflict Detection。
- Downstream Task Success。
- Harmful Join Rate：错误关联导致的业务动作比例。

### 主要技术风险

项目很容易退化成数据 profiling 或 schema matching 脚本；必须包含动态调查、跨系统证据综合和下游任务验证，才能体现 Agent 价值。

### 竞争与空白

DataHub、Snowflake、Looker、MDM 和知识图谱产品已经成熟。可从“面向 Agent 任务的跨系统语义诊断”切入，而不是做完整数据目录。

---

## 5. Tool / API Integration Contract Testing Agent

### 问题

Agent 的工具能被调用，但工具 schema、业务前置条件、错误恢复、幂等性和最终状态不符合 Agent 任务需要。

### 目标用户

Agent Engineer、API Platform Engineer、FDE、QA / Release Engineer。

### 现在怎么解决

写单元测试和 API contract tests；人工跑 happy path；故障发生后再补 test case。

### Agent 可以做什么

- 读取 OpenAPI / JSON Schema 和任务描述。
- 生成端到端任务及异常路径。
- 调用 Mock API，注入 401、403、409、500、timeout、部分成功。
- 判断 tool selection、参数、重试、幂等性和最终状态。
- 给出工具描述、schema 或 workflow 的修复建议。

### 为什么 Agent 比普通程序合适

工具选择和恢复策略依赖上下文；Agent 需要在收到错误后改变计划。固定 API contract test 仍是底层基础，Agent 负责多工具任务层的行为测试。

### 需要的数据

OpenAPI、工具描述、Mock API、业务规则、任务集、预期最终状态、错误注入配置。

### 没有企业数据如何模拟

使用开源订单数据和本地 Docker API；模拟查询、改址、退款、发票和工单工具；注入超时、权限错误、冲突状态和重复调用。

### 最小 MVP

5–8 个工具、20 个任务、5 类异常；输出工具调用轨迹、契约违反、恢复是否合理、最终状态和 release gate。

### 如何 Evaluation

- Tool Choice Accuracy。
- Parameter Accuracy。
- Contract Violation Recall。
- Recovery Success Rate。
- Duplicate Side-effect Rate。
- Final State Correctness。

### 主要技术风险

如果只测 schema，普通 contract testing 已经足够；必须覆盖动态工具选择、错误恢复和跨工具最终状态。与 Workato、MuleSoft、Boomi 的集成平台存在边界竞争。

### 竞争与空白

成熟集成平台负责连接和编排，但通常不是面向 Agent 行为的故障注入与安全回归测试。切口可限定在“Agent tool layer 的 pre-production test”。

---

## 6. Human Handoff & Exception Triage Agent

### 问题

Agent 无法完成任务时，需要判断何时升级人工、升级给谁、带上哪些上下文，并避免人工重新调查。

### 目标用户

客服运营、人工审核团队、Agent 产品经理、流程 owner。

### 现在怎么解决

固定阈值、人工查看对话、通用转人工按钮、人工重新收集信息。

### Agent 可以做什么

- 判断当前任务是否超出权限或证据不足。
- 选择合适的队列或专家。
- 汇总已验证事实、已调用工具和待决策事项。
- 生成可恢复的 handoff packet。
- 追踪人工结果并更新失败分类。

### 为什么 Agent 比普通程序合适

升级原因和接收团队依赖上下文；Agent 可以在多个来源中调查并动态生成结构化摘要。

### 需要的数据

客服对话、订单数据、政策文档、队列规则、人工处理结果、真实或合成的异常任务。

### 没有企业数据如何模拟

使用 Olist + 合成客服 ticket + tau-bench retail/airline 风格任务；定义退款、改址、身份不明、政策冲突和系统故障等升级场景。

### 最小 MVP

支持 5 类异常，输出升级与否、目标队列、结构化 handoff 和人工可恢复步骤。

### 如何 Evaluation

- Escalation Precision / Recall。
- Wrong Action Rate。
- Handoff Completeness。
- Human Rework Time。
- Resolution after Handoff。

### 主要技术风险

需要定义“正确升级”的 Ground Truth；没有真实运营数据时，队列规则只能合成。客服平台已有大量转人工能力，差异点应放在“保留证据和可恢复状态”。

---

## 7. Text-to-SQL Semantic Model Repair Agent

### 问题

自然语言转 SQL 的语法可能正确，但使用了错误表、错误 join、错误业务口径或不安全的查询。

### 目标用户

Analytics Engineer、BI owner、数据产品团队。

### 现在怎么解决

人工维护 semantic model、字段描述、示例 SQL 和验证查询。

### Agent 可以做什么

- 分析用户问题、schema、样本、业务定义和历史失败 SQL。
- 找出语义缺口并修改描述、关系或示例。
- 在只读数据库中执行验证。
- 运行回归测试并标记危险查询。

### 为什么 Agent 比普通程序合适

修复需要根据错误查询、schema、结果和业务语义决定下一步；但 SQL 执行和安全边界必须由确定性系统控制。

### 需要的数据

BIRD/BEAVER 等公开 Text-to-SQL 数据、Olist 数据、schema、业务口径、正确 SQL 和安全规则。

### 最小 MVP

只读数据库 + 20–30 个业务问题；Agent 对错误 SQL 给出语义诊断，提出 semantic model 修改，并验证是否改善。

### 如何 Evaluation

- Execution Accuracy。
- Semantic Correctness。
- Query Safety。
- Regression Rate。
- Harmful Query Rate。

### 主要技术风险

Snowflake Cortex Analyst、Looker 等已经强；如果只做自然语言查数，Agent 没有明显优势。应聚焦“发现并修复 semantic model 缺口”。

---

## 8. Long-run Cost / Latency / Reliability Optimizer Agent

### 问题

Agent 成功率可以接受，但 token、延迟、重试和模型路由使生产成本不可接受。

### 目标用户

AI Platform Engineer、SRE、FinOps、产品 owner。

### Agent 可以做什么

- 分析任务 Trace 和成本。
- 找出不必要的检索、过长上下文、重复调用和高失败工具。
- 运行不同模型/Prompt/工具策略的 replay。
- 输出质量、延迟、成本的 Pareto 建议。

### 适合程度

Agent 可以进行动态调查和权衡，但这是较成熟的可观测性/优化领域，且真实流量数据难以模拟。

### 最小 MVP 与 Evaluation

使用合成 Trace 和受控任务，比较不同策略的成本、P95 延迟、任务成功率和 SLO 违反率。

### 优先级

中低。更适合成为 Failure Diagnosis 或 Tool Testing 的扩展模块，而不是第一项目。

---

## 9. Grounding / Citation / Abstention Verifier Agent

### 问题

Agent 的答案有引用，但引用不支持结论；或者证据不足时仍然给出确定答案。

### Agent 可以做什么

把回答拆成 claims，重新检索证据，检查 claim-evidence 支持关系，判断是否应拒答或请求澄清，并将错误加入回归集。

### 为什么适合 Agent

需要多轮 claim 分解、检索、交叉验证和判断；不是简单的字符串匹配。

### MVP 与 Evaluation

使用公开政策文档和合成冲突版本；指标包括 citation precision、claim coverage、support rate、harmful hallucination rate 和 abstention quality。

### 主要风险

与 RAG Evidence Audit 高度重叠；建议合并为同一个更清晰的项目，而不是单独拆成两个产品。

---

## 10. Narrow Deployment Readiness Reviewer

### 问题

团队希望知道一个 Agent 是否达到生产门槛，但“readiness”通常被写成宽泛 checklist。

### Agent 可以做什么

读取 deployment bundle：任务定义、工具、权限、测试集、Trace、Ground Truth、SLO 和回滚方案；运行受控测试，检查失败恢复、权限和证据，输出风险登记表和 Go / No-Go 建议。

### 为什么适合 Agent

如果它只是填 checklist，不适合做 Agent；如果它能根据发现决定调查路径、运行测试、验证最终状态并解释风险，则有 Agent 价值。

### 最小 MVP

限定一个业务场景，例如客服退款 Agent；只检查五项：Ground Truth、工具契约、权限边界、失败恢复、引用支持。

### 主要风险

这是最容易“看起来完整、实际上不可验证”的方向。没有 Ground Truth 时，readiness 分数只是主观意见；不应一开始覆盖数据、集成、安全、合规、ROI 和组织变更全部范围。

### 建议定位

把它作为上述某个具体 Agent 的包装层或后续扩展，而不是第一版产品核心。

---

## 竞争格局与进入空白

| 领域 | 已有产品 / 项目 | 成熟度 | 作品集可切入的更小空白 |
|---|---|---:|---|
| Evaluation / Observability | LangSmith、Arize Phoenix、W&B Weave、Braintrust | 高 | Trace → 根因诊断 → 可验证修复 → 回归 gate |
| Enterprise Search / RAG | Glean、Microsoft、LlamaIndex、Unstructured | 高 | 多版本冲突、权威性、claim-level evidence |
| Agent Security | Google Agent Identity、Auth0 FGA、NeMo Guardrails、Lakera | 中高 | 开发阶段的多角色动作安全测试 harness |
| Data / Semantic | DataHub、Snowflake、Looker、MDM、知识图谱 | 高 | 面向 Agent 任务的跨系统实体/语义诊断 |
| Integration | Workato、MuleSoft、Boomi、API Gateway | 高 | Agent 工具层的异常恢复、幂等性和最终状态测试 |
| Customer Support / Workflow | Intercom Fin、ServiceNow、Salesforce Agentforce | 高 | 异常升级时的证据保留和可恢复 handoff |
| Deployment Readiness | FDE、咨询服务、内部平台和 checklist | 低至中 | 限定到一个可测试的 failure loop，而非通用 readiness 平台 |

---

# PART 5 — Scoring Matrix

## 评分方法

- 每项 1–5 分：5 表示更有利于个人作品集项目，1 表示明显不利。
- “技术可行性”和“数据可得性”按个人无真实企业环境的约束评分。
- “Evaluation 可行性”权重为 1.5；“数据可得性”权重为 1.5；其余维度权重为 1.0。
- 总权重为 11。相近证据保持相近分数，不为了制造整齐排名而人为拉开差距。

| 方向 | 真实性 | 频率 | 商业价值 | Agent 适配 | 技术可行 | 数据可得 | Eval 可行 | Demo 清晰 | 差异化 | 扩展性 | 加权分 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A. Eval + Failure Diagnosis | 5 | 5 | 5 | 4 | 4 | 5 | 5 | 5 | 2 | 5 | **4.55** |
| B. RAG Freshness / Conflict / Evidence | 5 | 5 | 4 | 4 | 4 | 5 | 5 | 5 | 3 | 4 | **4.45** |
| I. Grounding / Citation / Abstention | 5 | 5 | 5 | 4 | 4 | 5 | 5 | 5 | 2 | 4 | **4.45** |
| C. Permission & Action Safety | 5 | 4 | 5 | 4 | 3 | 5 | 5 | 4 | 3 | 5 | **4.36** |
| D. Entity / Semantic Readiness | 5 | 5 | 4 | 4 | 3 | 5 | 4 | 4 | 4 | 5 | **4.32** |
| E. Tool / API Contract Testing | 5 | 5 | 5 | 4 | 3 | 5 | 4 | 4 | 3 | 5 | **4.32** |
| F. Human Handoff & Exception Triage | 5 | 4 | 5 | 5 | 3 | 5 | 4 | 5 | 2 | 4 | **4.23** |
| H. Cost / Latency / Reliability | 5 | 4 | 5 | 4 | 3 | 4 | 4 | 4 | 2 | 5 | **4.00** |
| G. Text-to-SQL Semantic Repair | 4 | 4 | 4 | 3 | 3 | 4 | 5 | 4 | 2 | 4 | **3.77** |
| J. Narrow Readiness Reviewer | 4 | 3 | 4 | 3 | 4 | 4 | 3 | 4 | 2 | 5 | **3.59** |

### 评分解释

- A、B、I 的共同优势是：问题有多来源证据、公开数据和合成故障容易构造、指标可以落到 Ground Truth。
- C 的商业价值和真实性很高，但安全测试边界必须说清楚；它测试控制是否有效，而不是承诺系统绝对安全。
- D、E 的差异化较好，但要避免退化成普通 schema matching 或 API contract test。
- F 的 Demo 清晰度较高，但“应该升级给谁”高度依赖真实组织规则。
- H 的真实价值高，但需要真实流量分布才能证明优化收益，因此适合作为扩展。
- G 的公开数据和 Evaluation 很好，但市场已有成熟 Text-to-SQL 平台，Agent 优势需要放在 semantic repair。
- J 的叙事最贴近 ADRA，但范围和验证风险最大，因此分数反而较低。

---

# PART 6 — Top 5 推荐方向

## 1. Eval + Failure Diagnosis

**为什么值得进一步研究**：它直接对应“Demo 能跑但不知道为什么上线失败”，并天然连接 Agent workflow、tool use、Trace、Evaluation 和回归测试。

**最大优势**：公开数据不足不是致命问题，可以完全用 Mock 系统和故障注入构造 Ground Truth。

**最大风险**：Evaluation / Observability 赛道成熟，简单做一个日志问答 Agent 没有差异化。

**最难的地方**：证明根因诊断真的正确，而不是生成一段听起来合理的解释。

**看起来好但难验证的问题**：如果没有明确故障标签、预期最终状态和可复现 Trace，所有诊断评价都会变成主观评分。

## 2. RAG Freshness / Conflict / Evidence Audit

**为什么值得进一步研究**：问题具体、容易解释，公开文档和合成版本足以构造实验。

**最大优势**：可以把“AI 不准确”拆成过时、冲突、权威性、引用支持和应拒答五类可测错误。

**最大风险**：如果只是做 RAG 检索评测，容易与已有工具同质化。

**最难的地方**：定义不同来源的权威性和业务语义冲突 Ground Truth。

**看起来好但难验证的问题**：公开文档的权限和组织 owner 关系通常比企业真实情况简单，不能夸大外推。

## 3. Permission & Action Safety Testing

**为什么值得进一步研究**：Agent 与普通 RAG 的关键差异在于能执行动作；权限和副作用是生产阻塞点。

**最大优势**：Mock API、角色、策略和攻击内容都可以明确构造，Demo 的“允许/阻止”很直观。

**最大风险**：安全领域容易被误解为“安全认证”或“保证没有漏洞”。

**最难的地方**：覆盖自然语言变化、多步工具路径和误报/漏报权衡。

**看起来好但难验证的问题**：在有限 Sandbox 上通过，不代表真实企业环境安全；报告必须严格限定测试范围。

## 4. Cross-System Entity / Semantic Readiness

**为什么值得进一步研究**：比泛泛的“数据质量”具体，也更能体现企业 AI 落地的实际难点。

**最大优势**：Olist 和合成 CRM / 工单数据可以重现实体 ID、状态和金额口径冲突。

**最大风险**：很容易写成确定性 schema matching、数据 profiling 或 SQL 脚本。

**最难的地方**：建立正确的业务语义 Ground Truth，并证明错误实体关联会影响下游 Agent 任务。

**看起来好但难验证的问题**：公开数据中的实体关系通常比真实企业更干净；需要主动注入错误和歧义。

## 5. Tool / API Integration Contract Testing

**为什么值得进一步研究**：它贴近 FDE 的真实工作，也能直接展示多工具调用和错误恢复。

**最大优势**：Mock API 能完整控制 401、403、409、500、timeout、部分成功和重复副作用。

**最大风险**：如果只验证 schema，普通 contract test 已经足够。

**最难的地方**：定义合法的多步路径、恢复策略和最终业务状态，而不只是“API 返回 200”。

**看起来好但难验证的问题**：Mock 系统很容易过于理想化；必须加入真实感的错误、延迟、状态冲突和幂等性约束。

### 一个可替代的第 5 名：Human Handoff & Exception Triage

如果更重视面试演示的直观性，Human Handoff 是很好的替代方向；但它对真实运营队列、人工处理结果和升级规则依赖更大，Evaluation 的主观成分也更高。

---

# PART 7 — 研究判断

## 1. “Agent Deployment Readiness” 是否真实存在需求？

**判断：底层需求真实且强；作为一个统一产品类别，证据为中等。**

企业确实需要在生产前回答：数据能否支撑任务、工具是否安全、权限是否正确、失败能否恢复、质量是否有基线、上线后如何观察和回归。Deloitte、IBM、LangChain、FDE 招聘和企业工程案例都从不同角度支持这一判断。

但是“Deployment Readiness”目前更像一个由 FDE、AI Platform、Security、Data 和 Product 多个角色共同承担的工作集合，而不是已经标准化的单一软件类别。**这一区分很重要：需求存在，不代表可以直接做一个大而全的 Readiness Agent。**

## 2. 这个大方向是否范围太大？

**判断：是。**

它至少包含：

- Data readiness
- Data quality and semantics
- RAG freshness and evidence
- Tool / API integration
- Identity and permission
- Security and Prompt Injection
- Workflow and human handoff
- Evaluation and release gates
- Observability and diagnosis
- Reliability, latency and cost
- Compliance, audit and governance
- ROI and change management

这些问题的用户、数据、Ground Truth、风险边界和竞争产品都不同。把它们放进一个 MVP，会导致产品像一张 checklist，任何单项都不能做深，也无法证明 Agent 的实际贡献。

## 3. 最值得从 ADRA 切出的方向

按当前证据和项目约束，建议下一轮优先讨论：

1. **Eval + Failure Diagnosis**：最完整地体现 Agent 调查、工具使用、Evaluation 和工程闭环。
2. **RAG Freshness / Conflict / Evidence**：最容易用公开资料和合成版本做出可信实验。
3. **Permission & Action Safety Testing**：最能体现 Agent 相比普通问答系统的动作风险，但边界需要严格。
4. **Cross-System Entity / Semantic Readiness**：最贴近企业集成痛点，也较有差异化。
5. **Tool / API Contract Testing**：最贴近生产工程和 FDE 工作，适合用 Mock 系统验证。

## 最终项目决策建议

不要先决定“我要做 ADRA”，再找问题；应先决定一个可验证的失败闭环，再把它放进 ADRA 的总叙事：

> **ADRA 是 umbrella narrative；MVP 是一个 Ground-Truth-backed Deployment Failure Loop。**

也就是说，第一版应能清楚展示：

```text
一个受控业务任务
→ Agent 多步执行
→ 注入一个真实部署故障
→ Agent 调查多个工具/数据源
→ 生成诊断和有限修复
→ Ground Truth 验证结果
→ 回归测试决定是否放行
```

---

# 附录 A — 主要来源

## 行业与企业研究

1. [Deloitte — State of Generative AI in the Enterprise, Q3 2024](https://www.deloitte.com/us/en/about/press-room/state-of-generative-ai-Q3.html)
2. [Gartner — Survey on Generative AI Deployment, 2024](https://www.gartner.com/en/newsroom/press-releases/2024-05-07-gartner-survey-finds-generative-ai-is-now-the-most-frequently-deployed-ai-solution-in-organizations)
3. [McKinsey — The State of AI: How Organizations Are Rewiring to Capture Value, 2025](https://www.mckinsey.com/~/media/mckinsey/business%20functions/quantumblack/our%20insights/the%20state%20of%20ai/2025/the-state-of-ai-how-organizations-are-rewiring-to-capture-value_final.pdf)
4. [Stanford HAI — AI Index 2026: Economy](https://hai.stanford.edu/ai-index/2026-ai-index-report/economy)
5. [IBM — What Is AI-Ready Data?, 2025](https://www.ibm.com/think/topics/ai-ready-data)
6. [LangChain — State of Agent Engineering, 2026](https://www.langchain.com/state-of-agent-engineering)

## 企业与工程经验

7. [Anthropic — Building Effective Agents, 2024](https://www.anthropic.com/engineering/building-effective-agents)
8. [Anthropic — Contextual Retrieval, 2024](https://www.anthropic.com/engineering/contextual-retrieval)
9. [Anthropic — Demystifying Evals for AI Agents, 2026](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
10. [Anthropic — Writing Effective Tools for Agents](https://www.anthropic.com/engineering/writing-tools-for-agents)
11. [Anthropic — A Postmortem of Three Recent Issues, 2025](https://www.anthropic.com/engineering/a-postmortem-of-three-recent-issues)
12. [OpenAI — New Tools for Building Agents, 2025](https://openai.com/index/new-tools-for-building-agents/)
13. [OpenAI — Designing Agents to Resist Prompt Injection, 2026](https://openai.com/index/designing-agents-to-resist-prompt-injection/)
14. [OpenAI — AI in the Enterprise: Morgan Stanley Case Material](https://cdn.openai.com/business-guides-and-resources/ai-in-the-enterprise.pdf)
15. [OpenAI — Forward Deployed Engineer](https://openai.com/careers/forward-deployed-engineer-(fde)-seattle-seattle/)
16. [Google Cloud — Forward Deployed Engineer IV, GenAI](https://www.google.com/about/careers/applications/jobs/results/129988979490464454-forward-deployed-engineer-iv-genai-google-cloud?page=35&sort_by=date)
17. [Dialpad — Forward Deployed Engineer](https://job-boards.greenhouse.io/dialpad/jobs/8734067002)
18. [Coinbase — Building Enterprise AI Agents at Coinbase](https://www.coinbase.com/blog/building-enterprise-ai-agents-at-coinbase)
19. [Microsoft — ServiceNow and Microsoft Semantic Kernel Customer Case](https://devblogs.microsoft.com/agent-framework/customer-case-study-pushing-the-boundaries-of-multi-agent-ai-collaboration-with-servicenow-and-microsoft-semantic-kernel/)
20. [Intercom — Announcing Evals and Releases, 2026](https://www.intercom.com/blog/announcing-evals-and-releases/)
21. [Vercel — AI Gateway Production Index](https://vercel.com/blog/ai-gateway-production-index)
22. [Vercel — A New Programming Model for Durable Execution](https://vercel.com/blog/a-new-programming-model-for-durable-execution)

## 数据、检索与 Evaluation

23. [Adobe — Knowledge Graph RAG / Entity Resolution](https://arxiv.org/abs/2502.15237)
24. [tau-bench — A Benchmark for Tool-Agent-User Interaction](https://arxiv.org/abs/2406.12045)
25. [AWS — Evaluating the Reliability of RAG Applications](https://aws.amazon.com/blogs/machine-learning/evaluate-the-reliability-of-retrieval-augmented-generation-applications-using-amazon-bedrock/)
26. [Snowflake — Improving Cortex Analyst Text-to-SQL Accuracy](https://www.snowflake.com/en/blog/engineering/cortex-analyst-text-to-sql-accuracy-bi/)
27. [LangChain — Evaluation Types](https://docs.langchain.com/langsmith/evaluation-types)
28. [Arize Phoenix — Open-source AI Observability](https://github.com/Arize-ai/phoenix)
29. [Weights & Biases — Weave](https://wandb.ai/site/weave/)
30. [Braintrust — AI Agent Evaluation](https://www.braintrust.dev/learn/ai-agent-evaluation/v0)

## 身份、权限与安全

31. [Microsoft — Understand Copilot Connectors](https://support.microsoft.com/en-us/microsoft-365-copilot/understand-copilot-connectors)
32. [Google Cloud — Agent Identity, IAM Security Governance and Runtime Defense](https://cloud.google.com/blog/products/identity-security/whats-new-in-iam-security-governance-and-runtime-defense)
33. [Auth0 FGA — Modeling Agents](https://docs.fga.dev/modeling/agents)
34. [NVIDIA NeMo Guardrails — Agentic Security](https://docs.nvidia.com/nemo/guardrails/configure-guardrails/guardrail-catalog/agentic-security)
35. [OpenAI — AI Agent Link Safety](https://openai.com/index/ai-agent-link-safety/)

## 公开数据与事件案例

36. [Olist Brazilian E-Commerce Dataset](https://www.kaggle.com/olistbr/brazilian-ecommerce/metadata)
37. [BPI Challenge 2017 Process Log](https://figshare.com/articles/dataset/BPI_Challenge_2017/12696884)
38. [Moffatt v. Air Canada, 2024 BCCRT 149](https://www.canlii.org/en/bc/bccrt/doc/2024/2024bccrt149/2024bccrt149.html)
39. [The Guardian — DPD AI Chatbot Incident, 2024](https://www.theguardian.com/technology/2024/jan/20/dpd-ai-chatbot-swears-calls-itself-useless-and-criticises-delivery-firm)

---

# 附录 B — 研究限制与置信度

1. 企业很少公开失败率、成本、权限事故和真实 Agent Trace；因此本文能较好判断问题是否存在，但不能为所有问题提供精确行业发生率。
2. 供应商和平台资料往往同时承担产品营销功能；本文只把其中的工程事实作为证据，并避免把供应商自报指标泛化为全行业结论。
3. 公开数据能验证技术闭环，但不能完全代表真实企业的组织、网络、权限、合规和遗留系统复杂度。
4. “ADRA 需求存在”是高置信度的底层需求判断；“ADRA 已经是一个明确、成熟的独立 SaaS 类别”证据不足。
5. 五个推荐方向的项目适配性是中高置信度推断，仍需下一轮做小规模实验和竞争产品核验。

