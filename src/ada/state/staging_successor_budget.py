"""Approved finite staged window, added to the original stage ledger."""
import copy

STAGING_RETIRED_QUALIFICATION='priority-staging-retired-qualification'
STAGING_SUCCESSOR={
    'version':'priority-staging-successor-v1',
    'prior_plan_sha256':'c3888236fece7daf1b4c62fc607693ca29deb3b861e2553dc0f36dbd69a9e742',
    'prior_ledger_fingerprint':'f544455bdff1a91458e3377b642945eab99193bee44cb0338ef656d5ca36ea09',
    'retired_qualification_run_id':'c0cc14caa8e84ef6a8c93fc58c8680f0',
    'relation_reasoning':'relation-reasoning-v3',
    'max_stage_requests':462,'max_stage_runs':61,'max_new_requests':46,'max_new_runs':2,
    'max_stage_input_tokens':8740410,'max_stage_output_tokens':1827160,
    'max_stage_cost_micros':41000000,
}
STAGING_BASELINE={'runs':59,'requests':416,'occupied_micros':22960460,
                  'input_tokens':2240410,'output_tokens':1261452}
STAGING_SCHEDULES={
    'priority-qualification':(20000,100000,120000,100000,160000,100000),
    'priority-full-eight':(20000,)+(120000,)*8+(100000,160000,100000)+(160000,)*26,
}
STAGING_AUTHORIZATION={
    'approved_at_utc':'2026-10-28','human_confirmation':'批准',
    'confirmation_context':'批准累计41元及唯一资格7请求、语义达标后完整39请求窗口',
    'proposal_commit':'0e45428d26864988349fdc031eaa05fc10b7c658',
    'proposal_path':'docs/GATE_A_MAPPING_TASK_SPLIT_EXECUTION.md',
    'proposal_sha256':'c432a6709b01f9248e2db81b18beb7be97703bcfa123b78fd5f14b1c0d3bbddd',
    'policy_version':'gate-a-stage-plan-v30-priority-delivery',**copy.deepcopy(STAGING_SUCCESSOR),
    'version':'priority-staging-authorization-v1','extra_restarts':0,'transport_retries':0,
    'data_scope':'approved synthetic materials to Bailian Beijing; bounded candidates, '
                 'host scoring and sanitized trajectories to existing ChatGPT Codex reviewers',
}
