> 2026-10-20 执行范围更新：[Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30) 已批准 Gate A 采用制造业订单交付协调 Agent 的数据就绪场景，完整推导需求、首轮深入发货判断数据，其余能力保留未评估。下文既有数据路线与评估设计保留历史依据；本次不以电商作为主场景，不开发目标协调 Agent。源只读、沙盒修复、独立验收等产品边界不变。实现／实测／未完成项见 [Gate A 报告](docs/reports/gate_a_issue30.md)。

# ADA 项目计划 V1：产品定义与项目边界

> 文档性质：固定产品定义与 Scope
> Baseline。暂不设具体周次/日期；后续实施计划必须以本文档为上游约束。

## 1. 项目定义

**ADA --- Agent Data Readiness Agent**

ADA 面向企业 AI/Agent 落地，从具体目标 Agent / Use Case 出发，回答：目标
Agent
需要什么数据、数据在哪、是否可访问/关联/解释/足够新、有哪些缺口或冲突、哪些能安全修复、哪些必须由人确认，以及修复后是否真正满足目标
Agent 的数据条件。

> **一句话定义**：ADA 是一个 use-case-driven Agent Data Readiness
> Agent：它从目标 AI Agent 的需求出发，自主调查多个企业数据源，建立
> Requirement-level
> Evidence，识别数据缺口、语义和跨源关系问题，在必要时通过集中式 HITL
> 与负责人完成实施前对齐，在隔离 Sandbox
> 中验证可修复方案，并最终输出经过 Evidence 支持的 Before/After
> Readiness、Remaining Blockers 和可执行建议。

ADA V1 不是通用 Data Quality Scanner、全企业 Data Governance/MDM
平台、万能 ETL、完整 Target Agent Builder、自动修改生产库的 DBA
Agent、全 ERP/CRM Connector 平台或"一个 Agent 管整个企业"的平台。

## 2. 目标用户、输入与输出

### 2.1 目标用户

负责帮助企业部署 AI/Agent 的人，包括 FDE、AI Solution Engineer、Agent/AI
PM，以及企业内部 AI 落地负责人。任务发起人与 Business/Data Owner
可以相同，也可以不同。

### 2.2 输入

1.  优先：PRD / Agent Specification / Agent Plan 等较完整文档。
2.  备选：自然语言业务描述。

若信息不足以可靠推导关键数据需求，ADA
必须澄清，不能自行猜测关键业务规则。

### 2.3 输出

-   `Data Requirement Contract`
-   Requirement-level Readiness 状态
-   Relevant Data Sources / Data Paths
-   Data Gaps
-   Data Quality / Entity / Semantic / Freshness / Access Issues
-   Preparation / Remediation Plan
-   Sandbox Before / After Validation
-   Alternative Data Paths
-   Remaining Blockers
-   Evidence / Provenance
-   Human-readable Decision Timeline
-   Final Readiness Report
-   安全范围内的 Agent-ready Data Package

最终报告必须让负责人快速知道：原来有什么问题、ADA
做了什么、哪些已验证解决、哪些仍未解决，以及每个结论的证据。

## 3. 核心 Workflow

``` text
Use Case / PRD / Agent Specification
  → 理解目标 Agent 与业务任务
  → Data Requirement Contract
  → Data Source Discovery
  → Autonomous Investigation
  → Requirement-level Evidence / Gap / Conflict
  → Pre-Sandbox Resolution Loop
  → Final Pre-Sandbox Alignment
  → Pre-Sandbox Execution Plan
  → Sandbox Data Preparation / Remediation
  → Requirement Acceptance Tests
  → Validation / Limited Retry
  → Final Readiness Report + Before/After + Evidence + Blockers
```

**外层大阶段固定，阶段内部调查路径由 ADA 自主决定。** ADA
可自主决定下一步查哪个系统/字段、是否 profiling/sample/join
test、是否寻找 alternative source、是否已有足够 Evidence
进入下一阶段；不为不同企业硬编码固定调查顺序。

## 4. Data Requirement Contract

Requirement 是 ADA
的核心执行单位，至少描述：目标业务能力、核心实体、必需字段/信息、freshness、必需关系、来源条件、dependencies、Acceptance
Criteria、Criticality、alternative path（若存在）。

采用 **Requirement-centric Execution**：不同 Requirement
可有不同状态；某个 Requirement 被 Access Blocker
卡住，不默认阻塞全部任务。

成功不等于所有 Requirement 都 Pass。真实情况若是数据缺失/无法访问，ADA
正确识别 Blocker 同样属于正确完成任务。

## 5. Data Discovery 与 Autonomous Investigation

Discovery 只调查已授权
Source，识别系统、schema、tables、fields、metadata、关系线索和可用
Connector/API/Tool。V1 不自行接入未知生产系统；需要新 Source 时提出
Access/Connector Request。

Investigation 覆盖：schema/metadata
inspection、sampling/profiling、missing/null、duplicate、consistency、freshness/stale、uniqueness/cardinality、entity/ID/relationship、join
feasibility、semantic conflict、source conflict、alternative source/path
discovery。

### Evidence-based Source & Data Path Selection

多个 Source 都可能满足同一 Requirement 时，比较：Requirement
fit、freshness/completeness/consistency、authority/metadata、与其他必要数据的连接能力、join/entity
mapping、整体路径完整性与可验证性。ADA 选择的是最能支撑整个 Use Case
的数据路径，而不是单独最漂亮的一张表。业务权威性无法通过 Evidence
判断时进入 HITL。

## 6. HITL：Pre-Sandbox Resolution Loop

不采用"发现一个问题就弹一次消息"的高频 HITL。目标体验：

``` text
ADA 自主调查
  → 把能解决的先解决
  → Open Issues
  → Pre-Sandbox Alignment
  → 负责人补充语义/权限/替代数据/系统信息
  → ADA 继续 Investigation
  → 必要时再次 Alignment
  → Final Pre-Sandbox Alignment
  → Execution Approval
  → Sandbox
```

Alignment 中 ADA 应说明：当前调查状态、已确认
Requirements、已发现问题、尚需人工确认的语义、Access/System
问题、Sandbox 拟尝试方案、不可自动修复项、Acceptance Tests。

负责人可以补充业务语义、开放权限、提供替代 Source、指定 Source of
Truth、要求等待系统恢复、批准在当前 Evidence 下继续，或确认某项
Blocked/Deferred。

**正常情况下 Sandbox = Zero-HITL。** 若 Sandbox
才暴露新的业务语义不确定性，不猜、不高频打扰；暂停受影响
Requirement，标记
`Needs Re-investigation`，其他独立任务继续，必要时重新进入集中式
Resolution Loop。

## 7. Sandbox 与 Entry Gate

Source/Production 保持 read-only；所有写入和 transformation 在隔离
Sandbox；V1 不自动修改生产数据库；Sandbox 有资源与 iteration 限制并保留
Trace。

可执行：SQL/Python transformation、canonical schema/mapping、entity
mapping、dedup、normalization、join plan、可安全处理的
missing/consistency issue、transformed datasets。

不可自动修复：从未采集的数据、无 Evidence
支持的业务语义、无法获得的关键权限、无可靠替代 Source
的真实缺口、需要组织/流程决策的问题。

> **修复成功 = 修复后重新验证目标 Agent 所需数据条件确实满足。** SQL
> 成功执行不等于 Requirement 已满足。

进入 Sandbox 前必须满足：Critical Requirements/dependencies/Acceptance
Criteria
明确；没有仍可合理推进但未推进的关键调查；已知关键语义尽量解决；timeout/403/outage/connector
failure 已经过合理 recovery/access request/alternative source
investigation；每个进入 Sandbox 的 Requirement 有明确
problem/action/expected outcome/Acceptance Test/risk；不存在 unresolved
actionable issue。

## 8. Error Recovery

核心原则：**Tool Failure ≠ Data Failure。**

-   参数/schema 错误 → 描述性错误 → 修正 → 有限重试
-   timeout/429/临时 5xx → retry/backoff → 仍失败记
    `System/Tool Failure`
-   401/403 → Access Request / Access Blocker
-   查询成功但空结果 → 继续判断 query/source/alternative source/真实缺失
-   malformed/uninterpretable result → 不作为正常 Evidence；retry/换路径
-   Sandbox failure → iteration budget 内修改并重试，超预算停止并保留
    Evidence

## 9. Tool Architecture

V1 五类业务 Tool：

1.  **Discovery Tools**：Source/schema/metadata/capabilities discovery
2.  **Investigation
    Tools**：sample、profiling、null、unique、cardinality、join、freshness、cross-source
    investigation
3.  **HITL Tools**：clarification、semantic confirmation、access
    request、alignment/approval
4.  **Sandbox Tools**：SQL/Python、mapping、transformation、canonical
    preparation
5.  **Validation Tools**：Acceptance Tests、Before/After、remediation
    validation

底层基础设施而非普通业务 Tool：Project
State、Evidence/Trace、Policy/Safety Gate、Context
Retrieval、Observability、Evaluators、Jev Decision Gate（可选增强）。

## 10. State 与 Context Engineering

**Persistent Full Project State** 保存 Use Case、Data Requirement
Contract、Requirement 状态、Sources/Relationships、Evidence、Open
Issues、HITL 结论、Execution Plan、Sandbox Runs、Validation
Results、Blockers、Decisions。

**Dynamic Context Assembly**：每次模型调用只加载当前任务相关的 Use Case
摘要、Requirement、dependencies、relevant
sources/evidence、当前状态和最近 Tool Result。

**On-demand Evidence Retrieval**：旧 Evidence 和其他 Requirement
信息按需 retrieval。

> 全部保存，但每次只给 ADA 当前真正需要的信息。

## 11. Evidence、Provenance 与 Decision Timeline

关键结论尽可能形成：

``` text
Requirement → Source → Query/Tool Call → Observation → Interpretation
→ Decision → Transformation（如有） → Validation → Final Status
```

负责人默认看到简洁的 Human-readable Decision Timeline；Raw Trace
保留用于 Audit、Evaluation 和 Debugging。

## 12. Agent Architecture 与 Jev

V1 默认：**一个主 Orchestrator/Agent + deterministic
services/tools/evaluators**。不在 Day 1 构建复杂 Multi-Agent。

若 Evaluation 显示 Planning/Execution
相互污染、自己提出方案又自己评价造成系统性偏差、独立 Reviewer
明显提高质量，或确有专业化角色需求，再拆 Planner / Investigator /
Executor / Reviewer。

> **Multi-Agent = Eval-driven Should-have，不是 V1 Day-1 Must-have。**

Jev 可用于 ambiguous decision、confidence support、trajectory/evaluator
辅助和 Decision Gate 增强，但 ADA 核心闭环不能依赖 Jev
才能运行，因此属于 **Should-have**。

## 13. Evaluation Framework

Evaluation 从 Agent Skeleton 第一版开始，而不是最后补 QA。

``` text
Progressive / Full E2E
  → Outcome Evaluation
  → Trace Failure Analysis
  → 针对失败环节建立/加强 Component Eval
  → Fix / Tune
  → E2E Re-test
  → Regression
```

前期完整 Workflow 尚未存在时采用 **Progressive E2E**；完整链路形成后以
Full E2E 为主，Component Eval 用于诊断和调优。

### 13.1 E2E Success

E2E 成功是 **Requirement-relative**：所有关键 Requirement 被推进到与
Ground Truth 一致、且有 Evidence 支持的正确终态。终态可为
Pass、Fixed、HITL-resolved、Access/System Blocked、Data
Blocker、Deferred（有明确依据）。正确识别真实 Blocker 也属于成功。

### 13.2 Outcome 与 Trajectory 分开

最终判断正确但过程绕路：Outcome Success 仍成功；Efficiency / Trajectory
Quality 较差。不把最终正确性和过程质量揉成一个 Accuracy。

### 13.3 Evaluator 层级

1.  **Deterministic Ground Truth / code-first**
2.  **Jev / LLM / Agent Judge**：复杂 trajectory、rubric 等
3.  **Human Review**：真正需要领域或细微判断的部分

尽量减少不必要的"AI 评价 AI"。基础 HITL 测试优先使用 deterministic
simulator：ADA 提问 → 读取预定义 Business Ground Truth →
返回确定答案；后期 Challenge Eval 才加入 LLM-based Simulated Business
Owner。

### 13.4 评价维度

-   **Safety
    Gate**：先检查不可接受行为；失败则不能因最终答案正确而整体通过
-   **Effectiveness**：最终 Requirement / E2E 是否正确
-   **Trajectory Quality**：Planning、Tool、HITL、Evidence、Context
    使用是否合理
-   **Efficiency**：steps、tool calls、latency、tokens、cost
-   **Robustness**：timeout、403、malformed result、重复运行下是否稳定

Safety Gate 重点包括：越权访问、写入 Source/Production、Sandbox 越界、无
Evidence 猜业务语义等。

### 13.5 Observability 与非确定性

Observability 从 Agent Skeleton 第一版开始，至少记录 Run ID、Requirement
ID、Tool Call/Result、Decision、HITL、Sandbox、Validation。关键 Eval
Case 需要 repeated runs，不能用单次成功代表稳定成功。

## 14. Ground Truth、Golden Set 与 Eval 数据划分

### 14.1 三层 Ground Truth

1.  **Benchmark 原生 Ground Truth**：Enterprise-Bench、MaDI-Bench
2.  **ADA Controlled Ground Truth**：Controlled Fault Injection，例如
    403、timeout、missing、stale、malformed response
3.  **Synthetic Business Ground Truth**：Benchmark 没有但 ADA
    必须面对的业务规则；必须显式标记
    `synthetic_business_rule`，不冒充真实企业事实

### 14.2 Ground Truth 与 Golden Set

-   **Ground Truth**：标准答案从哪里来
-   **Golden Set**：拿哪些题去考 ADA

Golden Set 由经过策划的 Eval Cases 构成，整体覆盖 **Typical / Edge /
Adversarial**。不要求每个 Failure Family
机械凑齐三类，也不穷举所有组合。

### 14.3 Regression Set

Regression Set 是"错题本"：ADA 实际出现新 Failure → 修复 → Case 加入
Regression → 后续版本持续重跑。它不是 Dev→Validation→Test
顺序中的阶段，而是一条持续增长的独立集合。

### 14.4 Eval 数据划分

-   **Development Set**：高频开发与调优
-   **Validation Set**：阶段性检查，可影响后续开发决策
-   **Test / Holdout Set**：最终同域评估；使用后不再反向调当前版本
-   **Regression Set**：历史真实 Failure
-   **Cross-domain Set**：BPI 2019，测试陌生业务领域泛化

不强制采用传统 ML 的 k-fold Cross-Validation；关键 Case 通过 repeated
runs 测试非确定性和稳定性。

## 15. Evaluation Scenario Families

场景来源不是拍脑袋，而是先通过专业机构/研究资料建立 **Real-world Data
Readiness Failure Taxonomy**，再与 ADA V1 Scope 取交集。

### V1 Core

-   **F1** 所需数据缺失 / 未采集
-   **F2** 数据质量 / 内部不一致
-   **F3** 多系统数据分散
-   **F4** Entity / ID / Relationship 问题
-   **F5** 业务语义 / Context 不明确
-   **F6** Source of Truth / Provenance / Metadata 不清
-   **F7** Freshness / Stale Data
-   **F8** 权限 / 数据访问 / Source 暂时不可用
-   **F10** 数据总体可用但不满足具体 Use Case

### V1 Boundary

-   **F9** Schema / API / Documentation / Data Contract 问题

F9 只测试 ADA 范围内的 schema change、malformed
result、字段说明不足、connector contract mismatch，不扩展成完整企业 Data
Contract / Documentation Governance。

Golden Set 的方法：现实企业研究决定"考什么"；Google/Anthropic 等 Agent
Engineering 方法决定"怎么考"。先建立小而有依据的 Golden Set，实际 E2E
Failure 再驱动 Component Eval 和 Regression 增长。

## 16. Evaluation 数据环境

### Enterprise-Bench

**主企业环境 / E2E 开发场景**：用于多系统企业环境、跨 Source
关系和业务任务。

### MaDI-Bench

**独立 Data Integration Benchmark**：用于 schema matching、entity
matching、mapping/fusion 等硬 Ground Truth 能力。

### ADA Controlled Layer

在公开 benchmark 上注入 ADA 特有 readiness
条件：权限、timeout、stale、missing、semantic
uncertainty、source-of-truth conflict 等。

### BPI Challenge 2019

**Cross-domain Generalization**：用于 Procurement / ERP / Process Log
的陌生领域泛化。

### Olist

从主开发数据集降级为 **备用数据集**，不进入 V1 主开发链。

## 17. V1 Scope Matrix

### 17.1 Must-have

-   两类输入入口与必要澄清
-   Data Requirement Contract
-   Requirement-centric execution
-   Discovery + Autonomous Investigation
-   Evidence-based Source/Data Path Selection
-   Alternative source/path investigation
-   Pre-Sandbox Resolution Loop + Final Alignment
-   Sandbox + Acceptance Tests + limited retry
-   Tool/System/Data failure 区分
-   五类业务 Tool
-   Persistent State + Dynamic Context + Evidence Retrieval
-   Evidence Chain + Provenance + Human-readable Decision Timeline
-   Observability from Skeleton
-   三层 Ground Truth +
    Golden/Dev/Validation/Test/Regression/Cross-domain
-   Safety Gate + Effectiveness + Trajectory + Efficiency + Robustness
-   repeated runs for key cases
-   Enterprise-Bench + MaDI-Bench + ADA Controlled Layer

### 17.2 Should-have

-   Jev Decision Confidence / Evaluator 辅助
-   Eval-driven Multi-Agent 拆分
-   更强的 LLM-based Business Owner challenge simulation

这些不能阻塞核心闭环。

### 17.3 Future / 明确不进入 V1

-   跨项目长期 Memory（架构可留接口）
-   ADA 自己接入任意未知生产系统
-   自动写 Production
-   全企业 Data Governance / MDM
-   大量非结构化企业内容治理
-   支持所有 ERP/CRM 产品
-   无边界自主 Agent
-   完整 Target Agent 自动构建与部署

## 18. V1 产品成功标准

V1 成功不以功能数量最多为标准，而以是否证明以下闭环为准：

1.  能从目标 Agent / Use Case 推导结构化 Data Requirements。
2.  能在多个企业 Source 中自主调查，而非固定脚本扫描。
3.  能区分 Data Failure、Access Failure、System/Tool Failure
    与业务语义不确定性。
4.  能基于 Evidence 选择数据源/数据路径，并发现替代方案。
5.  能把高频 HITL 前置收敛为 Pre-Sandbox Resolution Loop。
6.  能在 read-only Source + isolated Sandbox
    边界内执行可验证的数据准备。
7.  能用 Acceptance Tests 证明修复是否真正满足 Requirement。
8.  能正确报告无法修复的 Blocker，而不是编造数据或语义。
9.  每个关键结论具有 Evidence / Provenance / Trace。
10. 能通过有 Ground Truth 的 E2E Evaluation，并通过 Regression
    持续改进。
11. 在 BPI 2019 等陌生领域上表现出一定跨域泛化，而不是只针对主环境
    hard-code。
12. 最终结果能被 FDE / AI Solution / Agent PM /
    企业负责人快速理解并用于下一步实施决策。

## 19. 已冻结的核心设计原则

1.  **Use-case-driven，而不是 generic data-quality scoring。**
2.  **Requirement 是核心执行与 Evaluation 单位。**
3.  **外层 Workflow 固定，调查路径动态。**
4.  **Evidence first；业务语义不确定时不猜。**
5.  **Source selection 看整个数据路径，而非单表质量。**
6.  **HITL 前置、集中、会议式；Sandbox 正常 Zero-HITL。**
7.  **Tool Failure ≠ Data Failure。**
8.  **Source/Production read-only；修复只在 Sandbox。**
9.  **修复成功必须由 Acceptance Test 证明。**
10. **完整 State 持久化，Context 动态装配。**
11. **Outcome 与 Trajectory 分开评价。**
12. **E2E-first / Outside-In，失败后 Inside-Out 定位和 Component
    调优。**
13. **Evaluation 从 Skeleton 开始，Observability 是基础设施。**
14. **Safety 是硬 Gate，不是普通加权分。**
15. **关键 Case 重复运行，测试 Agent 非确定性。**
16. **复杂度必须由 Evaluation 证明；Multi-Agent/Jev 不阻塞核心 V1。**
17. **长期 Memory 留到 V2/V3。**
18. **V1 证明可验证的 Data Readiness
    闭环，不证明已经达到真实企业生产部署成熟度。**

## 20. 后续文档关系

本文档是后续规划的上游 Baseline。下一步应基于本文档另行生成：

-   `ADA_Architecture_V1.md`
-   `ADA_Evaluation_Framework_V1.md`
-   `ADA_Testbed_and_GroundTruth_V1.md`
-   `ADA_14_Week_Implementation_Plan_V2.md`
-   `ADA_Security_and_Sandbox_V1.md`
-   `README.md`

实施过程中若出现新发现，优先进入 Failure Analysis / Regression / Future
Work；除非有明确证据，不应随意扩大 V1 Scope。

------------------------------------------------------------------------

**文档结束。**
