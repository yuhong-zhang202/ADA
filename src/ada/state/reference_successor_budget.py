"""One approved reference-contract successor; no reset or sender implementation.

The original StageLedger owns persistence and locking. These exact constants
describe its next append-only plan node, including the retained failed run.
"""
import copy

REFERENCE_CORRECTION_CAP=200000
REFERENCE_RETIRED_QUALIFICATION='priority-reference-retired-qualification'
REFERENCE_SUCCESSOR={
    'version':'priority-reference-successor-v1',
    'prior_plan_sha256':'71293188b0977744618f1b3f425f35ffa8c6b60366864015c2d416107618cbd9',
    'prior_ledger_fingerprint':'b7576104fe918148db293515837e1b94fbee348936c5736fb6acd847ebe8dc85',
    'retired_qualification_run_id':'dd269a9c2d3945b0b5f150a7047cc2e8',
    'reference_policy':'requirement-anchors-v1','mapping_policy':'mapping-groups-v1',
    'audit_policy':'action-audit-v2','correction_input_cap':REFERENCE_CORRECTION_CAP,
    'max_stage_requests':455,'max_stage_runs':60,'max_new_requests':44,'max_new_runs':2,
    'retired_ordinary_slots':1,'retired_correction_slots':1,
}
REFERENCE_BASELINE={'runs':58,'requests':411,'occupied_micros':22748548,
                    'input_tokens':2217370,'output_tokens':1240723}
REFERENCE_AUTHORIZATION={
    'approved_at_utc':'2026-10-26',
    'human_confirmation':'批准调整及有限窗口，按门槛连续推进（建议）',
    'proposal_commit':'cafe30cf722c456979356ea4c451b1d7dceaad5b',
    'proposal_path':'docs/GATE_A_REFERENCE_CAPACITY_DECISION.md',
    'proposal_sha256':'e65ee7c5015f2385a57e631fb166bc6c5e3c69346e155a6dac3b09ca3f01f754',
    'policy_version':'gate-a-stage-plan-v30-priority-delivery',**copy.deepcopy(REFERENCE_SUCCESSOR),
    'version':'priority-reference-authorization-v1',
    'max_stage_cost_micros':40000000,'extra_restarts':0,'transport_retries':0,
    'data_scope':'same approved synthetic materials to Bailian Beijing and bounded '
                 'candidate, host rubric and sanitized traces to existing ChatGPT Codex reviewers',
}
