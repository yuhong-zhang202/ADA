"""The single approved source_edges window and its original-ledger baseline."""

SOURCE_EDGES_RETIRED_QUALIFICATION = 'priority-source-edges-retired-qualification'
SOURCE_EDGES_SUCCESSOR = {
    'version': 'priority-source-edges-successor-v1',
    'prior_plan_sha256': '79cb1617d9a93a0914375930806f035847a149ceb7b155e8515f22ad11143028',
    'prior_ledger_fingerprint': '02292e9690090bf35cc41a6e580302a02f8bd2a2d425cbb9c93e4700bf42bae4',
    'retired_qualification_run_id': '66caaffd8e214059b475065535621f66',
    'relation_reasoning': 'relation-reasoning-v3',
    'normal_source_review': 'normal-source-review-v1',
    'relation_representation': 'shared-context-source-edges-v3',
    'qualification_rubric_sha256': '3e58126d3102b182642d53fb7118dc8585c15a2e0ffed26431cc2c24fe7f67b2',
    'max_stage_requests': 470, 'max_stage_runs': 64,
    'max_new_requests': 46, 'max_new_runs': 2,
    'max_stage_input_tokens': 8772568, 'max_stage_output_tokens': 1861107,
    'max_stage_cost_micros': 41000000,
}
SOURCE_EDGES_BASELINE = {
    'runs': 62, 'requests': 424, 'occupied_micros': 23296352,
    'input_tokens': 2272568, 'output_tokens': 1295399,
}
SOURCE_EDGES_AUTHORIZATION = {
    **SOURCE_EDGES_SUCCESSOR,
    'version': 'priority-source-edges-authorization-v1',
    'approved_at_utc': '2026-11-15',
    'human_confirmation': '批准该有限窗口',
    'confirmation_context': '限定接线、原账本副本验证和专门Review通过后，追加授权并启动唯一资格',
    'proposal_commit': '7df685076cd4b82707fa3dfe1d017e08aebb1968',
    'proposal_path': 'docs/GATE_A_SOURCE_EDGES_WINDOW_PROPOSAL.md',
    'proposal_sha256': '79a4dbbc532c9b6ddd371f65f5a3eb3231002142a22267e6e853a2bbb5ff8715',
    'qualification_grants_path': '/Users/yuhongzhang/Desktop/ADA/.workspaces/issue32-plus-controlled/.local/gate-a-source-edges-qualification-20261115/paid-knowledge-grants.json',
    'qualification_grants_sha256': '838e5d661d1ebf84fd3cab3433d176dd329f08d6154ec6df0555a4c7c806bcdb',
    'policy_version': 'gate-a-stage-plan-v30-priority-delivery',
    'extra_restarts': 0, 'transport_retries': 0,
    'data_scope': 'approved synthetic materials to Bailian Beijing; bounded candidates, '
                  'host scoring and sanitized trajectories to existing ChatGPT Codex reviewers',
}
