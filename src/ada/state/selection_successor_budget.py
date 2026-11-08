"""The single approved selection window and its original-ledger baseline."""

SELECTION_RETIRED_QUALIFICATION = 'priority-selection-retired-qualification'
SELECTION_SUCCESSOR = {
    'version': 'priority-selection-successor-v1',
    'prior_plan_sha256': '39dfdf1c4ba1a9349e047f4ad7fa213201f1319f74b2708e5b932b054909b969',
    'prior_ledger_fingerprint': 'fab912a2c286024ee41db7fe2b667588569179faa7a482cb2c4b7e3eb9fba2b6',
    'retired_qualification_run_id': '9b441c6fb78647cab983339c2f8dfa7e',
    'relation_reasoning': 'relation-reasoning-v3',
    'normal_source_review': 'normal-source-review-v1',
    'relation_representation': 'shared-context-selections-v2',
    'max_stage_requests': 469, 'max_stage_runs': 63,
    'max_new_requests': 46, 'max_new_runs': 2,
    'max_stage_input_tokens': 8769776, 'max_stage_output_tokens': 1854592,
    'max_stage_cost_micros': 41000000,
}
SELECTION_BASELINE = {
    'runs': 61, 'requests': 423, 'occupied_micros': 23238648,
    'input_tokens': 2269776, 'output_tokens': 1288884,
}
SELECTION_AUTHORIZATION = {
    **SELECTION_SUCCESSOR,
    'version': 'priority-selection-authorization-v1',
    'approved_at_utc': '2026-11-08',
    'human_confirmation': '我明确批准提交 5b78265 中的《Gate A 引用集合接口：唯一有限窗口申请》',
    'confirmation_context': '限定接线、原账本副本验证和专门Review通过后，追加授权并启动唯一资格',
    'proposal_commit': '5b78265a9dd08bfeafefa1e8b97ecd27b7c146b0',
    'proposal_path': 'docs/GATE_A_SELECTION_WINDOW_PROPOSAL.md',
    'proposal_sha256': 'f80b725ceda9e0c42fd62673925e62ec981b59026e08ab85e41bd3414d8f5c79',
    'policy_version': 'gate-a-stage-plan-v30-priority-delivery',
    'extra_restarts': 0, 'transport_retries': 0,
    'data_scope': 'approved synthetic materials to Bailian Beijing; bounded candidates, '
                  'host scoring and sanitized trajectories to existing ChatGPT Codex reviewers',
}
