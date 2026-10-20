# Issue #30：实现与续做记录

授权：[Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30) 及负责人本次执行指令。开始日期 2026-10-20（Europe/Berlin）。远端核实的起点 `0ce33b22bfb4355b7165cf5761702ede9b3b3ff7`；独立分支 `issue30-gate-a-20261020`。未合并、未关闭 Issue，未启动 Gate B/C。

## 任务分解

1. 核对基线、架构、ADR、候选数据、运行环境及计费；冻结首次调用前的全阶段限制。
2. 制造环境、完整目标说明书、源目录、正常业务资料、隔离负责人资料及评估条件。
3. 复用 LangGraph / SQLite / Proposal / Sandbox 边界，增加版本化合同、需求推导、动态调查、集中对齐、修复和独立验收。
4. 离线回归、真实 Docker、真实模型闭环；保留失败并有限修复重跑。
5. GA-AC-01～10 证据矩阵、可运行说明、六栏 PR、专门 Review 与意见闭环，交负责人验收。

## 已核实

- 顶层 ADA 是旧材料目录；实际 Git 主工作副本在 `.workspaces/ada-development`。所有本次修改在 `.workspaces/issue30-gate-a`。
- 已读取 Issue 全文、AGENTS、产品基线、架构、决策索引和相关 ADR、Gate A 实施计划、当前阶段及数据来源。Issue #30 明确批准制造业路线，历史工程与资格证据保持不改。
- 候选官方页面为 DOI `10.17632/pf2w725pw3.1`、2024-12-24 v1、CC BY 4.0。发布方说明 WMS 提取后有匿名化/随机化；尚待实际文件检查，不能当成生产/质检/可用库存资料。
- 2026-10-20 官方百炼定价页，北京固定模型 `qwen3.7-plus-2026-05-26` 输入 ≤256K：每百万输入 token ¥2、输出（含思考）¥8；预算不计优惠或免费额度。来源：https://help.aliyun.com/zh/model-studio/model-pricing

## 持久化与剩余工作

目前新阶段模型调用 0；尚未创建可发送调用的预算计划。首次付费前必须实现、测试并固定共享阶段总账、调用/token/重试/实验上限及最坏费用预留。总账必须位于所有工作树共同的项目位置，不能随运行目录清零。

当前正在进行第 1～2 项；上述均不是 Gate A 已交付证据。原始下载、原始模型轨迹和运行数据库仅保存在 Git 忽略的受控目录。每次正式运行保留独立 Manifest 和版本；不覆盖失败。


## 首次模型调用前实现状态

- 已实现完整版本化需求/动作合同、动态调查工具、受约束 owner 角色、共享阶段账本、LangGraph route/CLI、批准绑定、Docker identity view 与容器外实际数据 Acceptance；尚未声称真实 LLM 通过。
- 候选三文件下载哈希通过；使用 environment-v3（前两个环境保留为开发历史），新增发运不得先于对应质检计划的通用跨源日期条件。所有数据/条件版本按 Manifest 哈希固定。
- Docker probe v1 实际输出 14,834 bytes，before false / after true，22 checks；此为旧 environment-v2 的确定性工程证据，后续环境有 23 checks，需重新验证，不套用旧结果。
- 原 68 项相关测试通过；新增 Adapter 计费、超时保留、密钥投影隔离与完整上下文大小回归后，Gate A 定向 26 项通过。正式前扩展恢复/旧边界回归正在运行。
- 固定 PLAN 见 CLI 和 ADR-035，尚无付费请求。已在用户指定 shell 安全加载位置核验 Key 为 PRESENT，不是 API 有效性验证，不额外跑连通性。
- 已发布开工记录：https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6296277680
