# 当前工程阶段：开发基础与本地模型验证准备

## 第二轮模型筛选：Issue #12 Qwen 单次重试，待负责人验收

此前 Phase 0 的工程执行与如实记录已由负责人验收，但没有模型取得 S00 PASS，见[原报告](reports/issue12_phase0_20261011.md)。负责人最新 #6109340931 授权安全盘点后台资源后，允许 Qwen 原 CPU 配置一次新 cold，Granite 后续实验暂缓。本次没有可安全停止的 ADA 残留进程；静置两分钟后执行唯一获批加载，再次因相对真实 baseline 的 swap 增量 2612.94 MiB 触线而卸载，未发 S00 请求、未跑 warm。独立版本、资源及哈希证据见[重试报告](reports/issue12_qwen_retry_20261011.md)。本次待负责人验收；正式 Smoke、R01–R08、C 和默认模型切换均未启动。

## Issue #12：唯一固定 Metal 兼容预检，停止待决定

负责人[#6109596250](https://github.com/yuhong-zhang202/ADA/issues/12#issuecomment-6109596250)另批Qwen固定37层/fit off/FP16/8192/4096条件预检。独立准备提交`0c21bb0`上，120秒门槛满足后唯一加载约7.81秒就绪；日志显示37/37和正确context/KV。但新增核验器把实际设备名MTL0误拒绝，S00请求前停止卸载；这是软件有效性缺陷，不是模型能力失败。只离线修正并增加回归，未追加模型尝试；Thinking/工具/final/token仍未验证。运行5秒观察free1%，资源风险显著，不能声称更省内存或正式Smoke可行。见[独立报告](reports/issue12_qwen_metal_20261011.md)及[脱敏收据](../eval/results/issue12_qwen_metal_20261011.json)。等待负责人决定；Granite、正式Smoke、R01–R08及C保持未启动，默认模型不变。

用户随后明确暂停Qwen，仅处理PR#13 Review。[bb0eb851f4受审P1](https://github.com/yuhong-zhang202/ADA/pull/13#discussion_r4241853112)指出静置后缺少实时GGUF重校验：现已在claim/启动前重新检查size/SHA/架构/metadata，补四项离线回归，相关pytest66PASS。旧真实执行版本与raw均保留，未重载；最终修订head的复审状态见PR。free1%发生在生成前，仅一低值不等于连续阈值触发，但不能据加载成功认定下一次安全；新cold、背景减载条件或协议调整均须负责人决定。

[0e91497复审](https://github.com/yuhong-zhang202/ADA/pull/13#pullrequestreview-5483625289)另指出校验与启动之间文件替换窗口及manifest误标。仅离线新增不可写独立快照/描述符继承绑定、实际mode manifest及回归，73PASS；真实模型复制/调用0。已用授权claim仍保留并拒绝准备快照。未来快照约2.326GiB额外磁盘及新路径真实运行器兼容性待负责人决定，不在本次运行；旧Metal manifest误标公开解释、原raw不修改。新最终head专门Review状态以PR六栏为准，继续暂停Qwen及后续阶段。

d968d9c复审唯一P2为磁盘单测跨平台前提，已仅在测试中模拟Darwin/immutable条件并复测73PASS，生产runner不变；真实macOS封存测试仍保留，未宣称Linux/CI运行。最终测试修订head专门Review见PR，Qwen未重载。

## B 后、C 前的模型资格执行：Issue #10（已合并归档）

Issue #10 在独立分支按最终统一 S00/parser 协议重新执行：8B、9B 依序于 cold S00 超时，均未进入资格；两者 Smoke FAIL 后按原规则触发 3B。3B 新 cold/warm Smoke PASS，随后在新资格 Freeze 下从零完成 R01–R08 8×1；R03/R04/R05 出现 Critical Hard Failure，按规则不进入稳定性轮。**本机该轮无合格候选**，不改变产品默认模型。旧 Freeze、结果及 raw 哈希保持为历史诊断；新旧身份/资源/逐例证据见 [执行记录](reports/llm_qualification_20261008.md)。PR #11 已合并、Issue #10 已 completed；C / Issue #5 未启动。

## B 后、C 前的设计更新：Issue #8

当前 main 已包含 B：PR #7 最终受审 head `6d6493bfff497de01b62f38b2dbc295cdaded469` 已合并为 `030deecfb47ffa9df6ac2d6b27778665082d706b`，Issue #4 completed；B-AC-01～08 经负责人／云端验收全部 PASS。Issue #5 仍 open 且 C 未启动。下文 B 运行经过保留为历史记录，不是继续运行旧模型的授权。

Issue #8 独立分支 `issue-8-reasoning-qualification-design` 最初从 B head 起步；B 合并后，本设计 PR 已 retarget 到 main 并按合并后的 B 基线重新收口。设计职责细化见 [架构 §2.1–2.3](ARCHITECTURE.md)、ADR-034；[集中资格协议](LLM_QUALIFICATION.md) 与 eval-only R01–R08／schema／确定性 evaluator 已准备，软件自检和专门 Review 状态以本设计 PR 六栏为准。设计接受不等于完整 runtime 已实现。

负责人在 #8 明确淘汰两个旧 B 模型；仅正常删除 `qwen3.5:4b-q4_K_M` 与 `qwen3:4b-instruct-2507-q4_K_M`。前后清单、磁盘和 B 证据保持记录见 [清理收据](reports/b_model_cleanup_20261007.md)。B 所有结果、模板／digest、SQLite／数据保留；未来完全复现须重新下载相同权重。

Issue #8 设计提交时的历史状态（已由上方 Issue #10 实测记录取代）：当时新候选只有官方预筛和 Resource Smoke 方案，权重下载／运行 = NO、资格实跑 = NO；当时适配、预算和实跑尚待负责人授权。这些 NO 和待授权描述不表示 2026-10-08 当前状态。C 仍未启动；Issue #5 旧双模型整机负载约定已过时，必须先更新／确认 C 范围，不能按旧计划自动执行。Issue #4 已 completed。

## 以下保留 A/B 工程与历史执行记录

A、B 两组均已通过云端／负责人验收并合并：A 为 PR #6 / Issue #3，B 为 PR #7 / Issue #4。工程验收进度 **2/3 ≈ 66.7%**；分母仅为本阶段A/B/C三组，不表示ADA产品、工时或功能完成比例。C 仍未启动。旧计划日期是历史参考，没有新增承诺日期。

目标：在实际Apple M3、8GB MacBook上建立可复现开发环境与官方数据入口，然后分别验证最小可追踪运行链路和关键机制。任务A/B/C不是产品Gate A/B/C；本阶段是产品Gate A前置准备，不表示完整端到端已跑通。

| 组别／任务 | 交付与验收证据 | 依赖／启动条件 | 状态 |
| --- | --- | --- | --- |
| A：[Issue #3](https://github.com/yuhong-zhang202/ADA/issues/3) | [PR #6](https://github.com/yuhong-zhang202/ADA/pull/6)，受审881677caaa；合并5a80ed69b3 | 云端复核与负责人验收完成 | 已验收合并，Issue completed |
| B：[Issue #4](https://github.com/yuhong-zhang202/ADA/issues/4) | [PR #7](https://github.com/yuhong-zhang202/ADA/pull/7)，最小真实模型只读链路、程序门控、SQLite／证据与独立验收；clean rerun 10例×3次×2模型=60次 | 负责人／云端验收完成 | 已验收合并，Issue completed |
| C：[Issue #5](https://github.com/yuhong-zhang202/ADA/issues/5) | 跨进程恢复、幂等、半成品与当前约束复核；Docker真实负向边界测试；两模型必要整机负载下逐一验证；五路线设计走查 | A验收并获准合并、负责人启动；独立机制测试不依赖赢家，最终联调依赖已审查合并的B版本 | 未启动 |

ADR-033 中的 Qwen3.5-4B 与 Qwen3-4B-Instruct-2507 是已完成的阶段历史候选；B clean rerun 后两者均已淘汰并按 Issue #8 授权删除本地权重。新候选与资格协议见 ADR-034 / LLM_QUALIFICATION；C 不再沿旧双模型范围自动推进。

B真实起始main为`5a80ed69b3da77da3c5f574eb1b61679fb8ae717`，分支`issue-4-minimal-readonly-model-comparison`；A发布基线889a0d5仍为历史。冻结的`PRODUCT_SCOPE.md`不改。既有架构与ADR保持，本阶段按ADR-033暂缓云接口先行。

A验收时证据：两个全新Python 3.12.13隔离环境按最终锁安装，A审查修订后均有29项测试通过；Enterprise固定版本核心数据实际解析；Ollama 0.40.0回环端点可访问且零模型；原Colima a上的Docker最小容器退出0；MaDI必要文件实际配对检查通过，仅回传计数／哈希。以上是A历史记录，不证明完整业务、模型、恢复或隔离通过。

B最终交付：[PR #7](https://github.com/yuhong-zhang202/ADA/pull/7) 已合并。最小真实只读链路、历史主测与 clean rerun 均保留；clean rerun 60/60 完成，Qwen3.5 18/30、Instruct 6/30。最终 head `6d6493bfff...` 专门 Review 未发现重大问题，B-AC-01～08 均通过；详见[报告](reports/local_model_comparison.md)、[历史结果](../eval/results/b_local_models_20261007.json)、[clean结果](../eval/results/b_local_models_clean_rerun_20261007.json)和[Freeze](../eval/results/b_clean_freeze_20261007.json)。模型能力不足与 B 工程验收分开记录。

B补充验收（2026-10-07）：第一次主测保留为historical run，事后修正评分不能满足事前冻结要求。负责人批准以corrected scorer事前完整冻结后从零重跑：Freeze commit `c28c7f9daa7ccc7d37b32d383c0f098664c94258`，UTC 19:32:25建立，两模型新main批次共60/60、无中断／续跑、无缺失／重复，评分与全部SQLite重放完全一致，冻结组件和引用链检查通过；Qwen3.5 18/30、Instruct 6/30与历史修正结果相同。见[新Freeze](../eval/results/b_clean_freeze_20261007.json)、[新脱敏证据](../eval/results/b_local_models_clean_rerun_20261007.json)及报告。原历史文件SHA256不变，不覆盖轨迹或原评分。

B 补证最初只针对实验有效性与 B-AC-06；随后最终专门 Review 与负责人／云端复核均已完成，因此 B 整体验收现已通过。两环境正式前／后各96测试通过，追加收据验证后各99通过；模型实验与软件测试分开，未宣称CI通过。最终 Review 暴露的 Ollama runtime-env 证据边界已通过诚实降级声明处理并闭环，没有重跑模型或改成绩。C 仍未启动。

原阻塞及解除：Docker初次遇到socket长路径和资源压力，后续沿用同一Colima、恢复官方缓存、限制5GiB系统盘后运行成功；MaDI最初因未找到整体许可证暂停，负责人补充限定用途后核对官方基准下载／评估说明及具体文件，完成最小本地配对读取。见[数据记录](DATA_SOURCES.md)与[实际验证](DEVELOPMENT.md)。统一开放许可／商用／再分发权利仍未确认，不能推广为项目总权限。A实现、自检、Review与云端／负责人验收、合并收尾已完成；B结果以其交付PR为准。已批准移出：无。未降低A-AC-05/06。

B 的最小只读链路与两模型比较现已验收并合并；范围外仍包括 C 恢复／隔离实现、付费／云端调用、Web、企业部署、多智能体、产品长期记忆、完整基准评估及BPI全量下载。B 的完成不构成启动 C 的授权；整体设计走查仍无结论。A/B 历史记录及证据限制继续保留。

写入核对（2026-10-07）：首次工具只报`Failed to write file`，没有底层错误码，不能确定该次失败由磁盘或权限导致。随后重试已保存本计划；当时确认目标卷约25GiB可用、目录／文件可写、全文可读取，保留已有内容。Docker历史启动失败不等于当前磁盘仍不足；现有实例的最小容器实测已通过，C的隔离／恢复／整机模型验证仍未执行。
