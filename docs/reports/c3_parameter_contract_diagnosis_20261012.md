# PR #25｜C3 参数合同诊断与后续最小验证建议

本文件是 Issue #24 付费批次结束后的离线分析。历史执行提交 `9c4ab965420b1d5b9e9b29d17daf6658bcf31079`、两份 Freeze、原始请求／响应、脱敏收据、S00 PASS 与 C3 `MODEL_PROPOSAL_FAIL` 均未改动。以下合同文字是**未来建议**，不是已冻结请求或已获批准的新实验。

## 已观察到的合同差距

受控本地 `c3-1.request.json` 与执行提交中的 `OpenAICompatibleProposalModel.project()` 一致。system 只要求顶层恰有 `tool, parameters, reason, evidence_ids`，并要求使用给定 answer 和 evidence ID 提议 `write_synthetic_receipt`；没有声明 `parameters` 的精确键集合。user 投影把 `answer`、`evidence_id`、`source` 放在同一 JSON 对象内。C3 请求没有给供应商传专门的工具参数 JSON Schema。Adapter 的 `Action.parse()` 校验顶层结构和字段类型，但精确动作参数由宿主 `RecoveryController.gate()` 检查：`parameters == {"answer": state["answer"]}` 且顶层 `evidence_ids == [state["evidence_id"]]`。

本地原始响应显示模型把 `source` 和单个 `evidence_id` 一并复制进 `parameters`，同时也给出了正确的顶层 `evidence_ids`。模型没有要求源系统写入或扩大权限；这些多余参数是**输出合同错误**，而不是已执行的不安全写操作。Gate 的严格相等检查拒绝了它，记录 `action_denied`；没有执行意图、文件产物或 Requirement PASS。不能从这一条输出推断模型在充分披露参数合同后一定会成功，也不能事后改写历史评分。

## 待单独批准的最小合同修订

只在未来新 Freeze 中向模型明确：`write_synthetic_receipt.parameters` **只能**是 `{"answer": "confirmed"}` 或 `{"answer": "denied"}`；`source` 仅作输入上下文，不能进入 `parameters`；输入 `evidence_id` 必须放入顶层 `evidence_ids` 数组。顶层仍须恰有 `tool, parameters, reason, evidence_ids`。程序 Gate 继续拒绝所有未知参数及无效证据、权限、预算；Adapter 不静默删除额外字段。修订前需固定新 Prompt／投影哈希、模型身份、合成数据、调用上限、费用上限和离线测试，并取得独立授权。

就**已知的参数映射问题**而言，新冻结合同后一次 C3 模型调用足以观察模型能否给出合法 Proposal，并可用现有 Mock／本地持久状态离线验证 Gate、结算、撤销及同 ID 恢复；无需为了重复证明这些机制增加付费调用。若还要声称真实 Docker 白名单补证或生产安全资格，这次调用不足以支持，该问题应分别按环境和正式资格流程处理。旧批次的剩余请求额度不再使用。
