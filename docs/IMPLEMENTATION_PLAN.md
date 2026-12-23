# ADA MVP 实施计划 V1

> 本页按原样记录早期计划。文中的“当前”、依赖和授权均以对应历史节点为准。请先读[当前进展](CURRENT_SPRINT.md)，再按需查[历史工程记录](SPRINT_HISTORY.md)。

> 当前执行依赖补充（Issue #8）：下文日期和模型起步安排是历史计划，不据此自动推进。B clean rerun、最终审查、负责人／云端验收与 PR #7 合并均已完成；Issue #4 completed。新候选采用前仍依次需要本设计交付、负责人另行批准 Resource Smoke、资源通过后推理资格实跑及模型取舍；均未启动。C 的旧双模型负载范围已过时，必须由负责人先核对／更新，并再次明确启动 C。详见 [CURRENT_SPRINT](CURRENT_SPRINT.md) 与 [LLM_QUALIFICATION](LLM_QUALIFICATION.md)，不重排下文产品 Gate 或承诺日期。

> **文档性质**：ADA MVP 实施计划（Execution Plan）\
> **上游约束**：`ADA_Project_Plan_V1_Product_Definition_and_Scope.md`\
> **计划起点**：2026-09-22\
> **目标**：优先在 10 月中下旬形成可写入简历的 MVP，并在 10
> 月底形成可稳定 Demo 的 Strong MVP。\
> **时间约束**：10 月 2 日、10 月 6
> 日有出行安排，这两天不安排关键交付；相关工作前置或后移。\
> **原则**：产品定义与 Scope Baseline
> 不因赶工随意改变；本实施计划可根据实际开发速度滚动调整。

------------------------------------------------------------------------

## 1. 三个交付节点

### Gate A｜First Full E2E

**目标日期：10 月 18--19 日（Stretch Goal）**

第一次完整跑通：

``` text
Use Case
→ Data Requirement Contract
→ Discovery
→ Investigation
→ Pre-Sandbox Resolution
→ Execution Plan
→ Sandbox
→ Validation
→ Final Report
```

此时允许系统仍不够稳定、Eval Case 较少、UI 简单。

### Gate B｜Resume-ready MVP

**目标日期：10 月 25--26 日（Commit Goal）**

达到"可以正式写进简历"的最低标准：

-   至少一个完整企业场景稳定跑通；
-   ADA 不是固定脚本，Investigation 存在真实自主决策；
-   能正确处理至少一组 Pass / Fix / HITL / Blocker / Access-System
    Failure；
-   Sandbox 修复有 Before / After Acceptance Test；
-   关键结论有 Evidence Chain；
-   有基础 Golden Set 与 E2E Evaluation 结果；
-   Safety Gate 生效，Source 保持 read-only；
-   有 README 初稿、架构图和可复现 Demo 路径；
-   关键 Case 有 repeated runs，不只展示一次"碰巧成功"。

达到 Gate B 后即可把 ADA 放入简历并开始投递，不必等待完整 V1。

### Gate C｜Strong MVP

**目标日期：10 月 31 日左右**

在 Resume-ready MVP 上补齐：

-   修复主要 E2E Failure；
-   扩充 Golden / Regression Cases；
-   稳定性与 Error Recovery；
-   更完整的 Evaluation Report；
-   README、架构图、Demo Script；
-   3--5 分钟可演示流程。

------------------------------------------------------------------------

## 2. 每周工作原则

如果时间允许，建议 ADA 作为当前主项目，按 **约 25--35
小时/周**规划；不是硬性工时 KPI。

每周都采用：

``` text
Build
→ Progressive / Full E2E
→ Observe Trace
→ Find Failure
→ Component Fix
→ E2E Re-test
→ Regression
```

从第一版 Skeleton 起就保留：

-   Logs
-   Traces
-   Metrics
-   Run ID / Requirement ID
-   Tool Call / Result
-   Decision
-   Evidence

不允许"先把所有功能写完，最后再补 Evaluation"。

------------------------------------------------------------------------

# 3. 周计划

## Sprint 0｜09/22--09/27

### 目标：把"设计完成"转换成真正可开发的工程骨架

### 最低必须完成

-   冻结并引用 Product Definition & Scope Baseline；
-   建立 Git 仓库目录结构；
-   下载并跑通 Enterprise-Bench 的核心数据/环境；
-   下载 MaDI-Bench，并确认 Ground Truth 文件可读取；
-   确认 BPI 2019 可获得，但本周不开发 BPI；
-   建立 ADA Agent Skeleton；
-   定义核心结构：
    -   `UseCase`
    -   `DataRequirement`
    -   `Evidence`
    -   `RequirementState`
    -   `Decision`
    -   `ToolResult`
-   建立 Project State v0；
-   从第一天接入基础 Logs / Trace；
-   建立最小 Tool Interface；
-   跑通一个最小 smoke test：

``` text
Use Case → ADA → structured output
```

### Evaluation

-   确认一次 Run 可以完整回溯；
-   确认 Ground Truth / Synthetic Rule / Fault Injection 能被明确区分。

### 本周完成标志

> **ADA 已经"存在"了，而不是只有产品文档。**

### Stretch

-   建第一个极小的 E2E Eval Case；
-   初步 Fault Injection harness。

------------------------------------------------------------------------

## Sprint 1｜09/28--10/04

### 目标：Use Case → Data Requirement → Data Discovery 跑通

> **10/02 出行：不安排关键任务。核心工作尽量在 09/28--10/01 完成。**

### 最低必须完成

-   PRD / Agent Specification 输入；
-   自然语言 Use Case 输入；
-   信息不足时的 clarification；
-   生成结构化 `Data Requirement Contract`；
-   Requirement dependency / Criticality / Acceptance Criteria
    基础结构；
-   Discovery Tools v0：
    -   source discovery
    -   schema inspection
    -   metadata inspection
-   Enterprise-Bench 主场景至少选定 1 个 Target Agent / Use Case；
-   Progressive E2E：

``` text
Use Case
→ Requirement Contract
→ Relevant Source Discovery
```

### Evaluation

-   建 Development Eval Cases；
-   对 Requirement 与 Source Discovery 做第一次 E2E 检查；
-   记录 Failure，不追求局部完美。

### 本周完成标志

> **ADA 能理解"企业想做什么 Agent"，并开始自己寻找它需要的数据。**

### Stretch

-   alternative source/path 初版；
-   Dynamic Context Assembly v0。

------------------------------------------------------------------------

## Sprint 2｜10/05--10/11

### 目标：Autonomous Investigation 成为真正的核心能力

> **10/06 出行：当天不安排关键交付。10/05 做轻量准备，主要开发集中在
> 10/07--10/11。**

### 最低必须完成

-   Investigation Tools v0：
    -   sampling
    -   profiling
    -   null / duplicate
    -   uniqueness / cardinality
    -   freshness
    -   join test
    -   entity / ID relationship
-   ADA 能根据 Tool Result 自主决定下一步调查动作；
-   Tool Failure ≠ Data Failure 的错误分类；
-   timeout / 403 / malformed / empty-result 至少有基础处理；
-   Evidence Chain v0；
-   Requirement-level State；
-   Progressive E2E：

``` text
Use Case
→ Requirement
→ Discovery
→ Autonomous Investigation
→ Evidence / Gap
```

### Evaluation

-   先跑 E2E；
-   从 Trace 找最大 Failure；
-   只对真正暴露问题的 Component 建针对性 Eval；
-   将已修复 Failure 加入 Regression。

### 本周完成标志

> **ADA 不再只是"按脚本检查数据"，而开始根据 Evidence 自主调查。**

### Stretch

-   MaDI-Bench 接入一部分 schema/entity Ground Truth；
-   Source/Data Path comparison v0。

------------------------------------------------------------------------

## Sprint 3｜10/12--10/18

### 目标：Pre-Sandbox Resolution + Sandbox 闭环

### 最低必须完成

-   Open Issues 汇总；
-   Pre-Sandbox Alignment / HITL v0；
-   deterministic HITL simulator；
-   Final Pre-Sandbox Alignment；
-   `Pre-Sandbox Execution Plan`；
-   Sandbox Entry Gate；
-   Sandbox SQL/Python execution；
-   Source read-only enforcement；
-   至少支持：
    -   mapping / normalization
    -   join repair 或 canonical mapping
    -   一类可修复 data-quality issue
-   Requirement Acceptance Test；
-   Before / After Validation；
-   Final Report v0。

### 本周最重要任务

尝试第一次 **Full E2E**：

``` text
Use Case
→ Requirement
→ Discovery
→ Investigation
→ Resolution
→ Sandbox
→ Validation
→ Report
```

### Evaluation

-   Safety Gate 首次完整执行；
-   Full E2E Trace；
-   记录第一次完整 Failure Taxonomy；
-   不要求一次跑得漂亮。

### 本周完成标志

> **Stretch：10/18--10/19 前第一次完整 E2E 跑通。**

------------------------------------------------------------------------

## Sprint 4｜10/19--10/25

### 目标：从"能跑"变成"可写简历 MVP"

这一周不优先加新功能，而优先修 E2E 最大 Failure。

### 最低必须完成

-   运行初始 Golden Set；
-   Golden Set 总体覆盖 Typical / Edge / Adversarial；
-   覆盖核心 Outcome：
    -   Pass
    -   Fix
    -   HITL-resolved
    -   Blocker
    -   Access/System Failure
-   对关键 Cases repeated runs；
-   修复主要 Requirement / Investigation / Tool / Sandbox Failure；
-   Regression Set 建立；
-   Safety Gate 稳定；
-   输出基础指标：
    -   Effectiveness
    -   Trajectory Quality
    -   Efficiency
    -   Robustness
-   README v0.1；
-   Architecture Diagram v0.1；
-   一条可复现 Demo 流程。

### Resume Gate

如果以下全部满足，即认定 **Resume-ready MVP**：

1.  一个完整企业 Use Case 可稳定 E2E；
2.  有自主 Investigation；
3.  有真实 HITL / Resolution 机制；
4.  有 Sandbox Before/After；
5.  有 Evidence Chain；
6.  有 Ground Truth 驱动的 Evaluation；
7.  有 Safety / Error Recovery；
8.  有可展示的量化结果；
9.  GitHub/README 能解释"ADA 做什么、为什么有意义、怎么验证"。

### 本周完成标志

> **10/25--10/26：Commit Goal------正式可写简历并开始投递。**

------------------------------------------------------------------------

## Sprint 5｜10/26--10/31

### 目标：Strong MVP，提升秋招尾段投递质量

### 最低必须完成

-   扩充代表性 Golden Cases；
-   Regression 全量跑；
-   修复最明显的稳定性问题；
-   Error Recovery 加强；
-   repeated-run 稳定性结果；
-   Evaluation Report v0.1；
-   README 完善；
-   Architecture Diagram 完善；
-   3--5 分钟 Demo Script；
-   Demo screenshots / recording preparation；
-   简历项目描述初稿。

### 暂不阻塞 Strong MVP 的内容

-   Jev 深度集成；
-   复杂 Multi-Agent；
-   Long-term Memory；
-   BPI Cross-domain；
-   大规模 UI；
-   全量 Enterprise Connector；
-   完整 Production deployment。

### 本周完成标志

> **10 月底：ADA Strong MVP，可用于秋招尾段投递和面试项目讲解。**

------------------------------------------------------------------------

# 4. MVP 前的优先级

## P0｜任何情况下不能砍

-   Requirement Contract
-   Discovery + Autonomous Investigation
-   Evidence Chain
-   Pre-Sandbox Resolution
-   Sandbox + Acceptance Test
-   Final Readiness / Blocker 判断
-   Error Recovery 基础
-   Observability
-   Ground Truth Evaluation
-   Safety Gate

## P1｜尽量在 10 月底前完成

-   MaDI-Bench 更完整接入
-   Golden Set 扩展
-   repeated runs
-   Regression automation
-   README / Architecture / Demo
-   Dynamic Context Retrieval 完善

## P2｜MVP 后再决定

-   Jev
-   Multi-Agent
-   Long-term Memory
-   BPI Cross-domain generalization
-   更复杂 UI
-   更多 Connector / Domain

------------------------------------------------------------------------

# 5. 数据与 Evaluation 使用顺序

### Enterprise-Bench

从 Sprint 0 开始作为主企业环境，承担主 E2E 场景。

### MaDI-Bench

MVP 前只接入对 ADA 最有价值的 Ground Truth 能力，不要求一次吃完整个
benchmark。

### Controlled Fault Injection

从 Sprint 0/1 开始逐步加入： - missing - stale - 403 - timeout -
malformed result - source conflict - semantic uncertainty

### BPI 2019

**不进入 MVP Critical Path。**\
Strong MVP 完成后再作为 Cross-domain Generalization。

------------------------------------------------------------------------

# 6. 进度控制规则

如果某周落后，不通过"砍 Evaluation / Evidence / Safety"追进度。

优先砍：

1.  UI 美化；
2.  Jev；
3.  Multi-Agent；
4.  Long-term Memory；
5.  更多 Connector；
6.  更多 Domain；
7.  非关键 Scenario 数量。

如果某周提前完成，则按顺序加：

1.  E2E Failure 修复；
2.  Golden/Regression Coverage；
3.  repeated-run 稳定性；
4.  MaDI Ground Truth；
5.  README / Demo；
6.  再考虑 Should-have。

------------------------------------------------------------------------

# 7. 当前时间预估

在 ADA 成为主要投入项目、每周约 25--35 小时且 10/02、10/06
降低工作量的前提下：

-   **第一次 Full E2E：10/18--10/19，Stretch**
-   **Resume-ready MVP：10/25--10/26，主要承诺目标**
-   **Strong MVP：10/31 左右**
-   **完整 ADA V1：MVP 后继续规划，不在本文件提前锁死日期**

这不是保证日期；真正的判断依据是各 Gate
是否满足，而不是日历到了就宣布完成。

------------------------------------------------------------------------

# 8. MVP 完成后的下一步

达到 Strong MVP 后暂停扩功能，先复盘：

-   E2E 最大 Failure 在哪里？
-   哪些能力真正需要 Multi-Agent？
-   Jev 是否有明确增益？
-   Golden/Test Coverage 是否足够？
-   是否开始 BPI Cross-domain？
-   是否需要 UI/Productization？
-   秋招反馈暴露了哪些作品集缺口？

再据此制定 **ADA Post-MVP Implementation
Plan**，而不是现在提前把后续全部锁死。
