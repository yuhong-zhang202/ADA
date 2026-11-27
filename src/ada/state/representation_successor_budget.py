"""The one approved representation window; all prior expense stays occupied."""
import copy

REPRESENTATION_RETIRED_QUALIFICATION='priority-representation-retired-qualification'
REPRESENTATION_SUCCESSOR={
    'version':'priority-representation-successor-v1',
    'prior_plan_sha256':'886241cd359fb347724a448b9dd775416b6898d989127719d90ad790882672bc',
    'prior_ledger_fingerprint':'b0401cb0911cf4e7cea5f61c2f2fa080a9008185be8ba11cfb88d37e3181ba98',
    'retired_qualification_run_id':'0c2999a2f1854779ad88889e50c5b19d',
    'relation_reasoning':'relation-reasoning-v3',
    'normal_source_review':'normal-source-review-v1',
    'relation_representation':'shared-context-fields-v1',
    'max_stage_requests':468,'max_stage_runs':62,'max_new_requests':46,'max_new_runs':2,
    'max_stage_input_tokens':8767170,'max_stage_output_tokens':1848002,
    'max_stage_cost_micros':41000000,
}
REPRESENTATION_BASELINE={'runs':60,'requests':422,'occupied_micros':23180716,
                         'input_tokens':2267170,'output_tokens':1282294}
REPRESENTATION_AUTHORIZATION={
    'approved_at_utc':'2026-10-28','human_confirmation':'点错了，批准具体有限窗口方案',
    'confirmation_context':'更正误选保持离线；批准692f1e5所载唯一有限窗口，接线副本验证和专门Review先于启动',
    'proposal_commit':'692f1e5426f17ccbf9c607aed2b3ad1ebb2338ed',
    'proposal_path':'docs/GATE_A_REPRESENTATION_WINDOW_PROPOSAL.md',
    'proposal_sha256':'d9ea2230bb9a7844e15273cd5367ae6b95d1fb64d7b738f2b4442425defb6d80',
    'policy_version':'gate-a-stage-plan-v30-priority-delivery',**copy.deepcopy(REPRESENTATION_SUCCESSOR),
    'version':'priority-representation-authorization-v1','extra_restarts':0,'transport_retries':0,
    'data_scope':'approved synthetic materials to Bailian Beijing; bounded candidates, '
                 'host scoring and sanitized trajectories to existing ChatGPT Codex reviewers',
}
