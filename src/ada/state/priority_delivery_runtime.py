"""V30 hooks for the existing StageLedger and one human-approved finite window.

No separate ledger or sender. All admissions run inside StageLedger's existing
transaction and sender lock. AUTHORIZATION records the explicit human approval;
run manifests and model outputs cannot replace or extend it.
"""
import copy
from datetime import datetime,timezone
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as policy
from ada.state.control import Reservation
from ada.state.reference_successor_budget import REFERENCE_AUTHORIZATION,REFERENCE_BASELINE

from ada.state.staging_successor_budget import STAGING_AUTHORIZATION,STAGING_BASELINE
from ada.state.representation_successor_budget import REPRESENTATION_AUTHORIZATION,REPRESENTATION_BASELINE

from ada.state.selection_successor_budget import SELECTION_AUTHORIZATION, SELECTION_BASELINE
from ada.state import plan_link_window as plan_link
from ada.state import incremental_window as incremental
from ada.state.source_edges_successor_budget import SOURCE_EDGES_AUTHORIZATION, SOURCE_EDGES_BASELINE

# The owner-approved shared ledger; software backups never acquire spending rights.
SELECTION_LEDGER_PATH = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.local/gate-a-stage-issue30/gate-a-issue30.sqlite')
SELECTION_RUNS_DIRECTORY = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/issue32-plus-controlled/.local/gate-a-priority-paid-20261025/runs')

VERSION=policy.VERSION
AUTHORIZATION={
    'version':'priority-human-authorization-v1',
    'approved_at_utc':'2026-10-25',
    'human_confirmation':'确认，请继续',
    'confirmation_context':'恢复有限付费窗口',
    'proposal_commit':'361dbae9afd178bb77bd9d6ddb715025450534e2',
    'proposal_path':'docs/GATE_A_PRIORITY_EXECUTION_APPROVAL.md',
    'proposal_sha256':'b8723628aabc17be1d289a590dd1791e0bf38aeea5982ee36823d8f948e1d6a3',
    'policy_version':VERSION,
    'prior_plan_sha256':policy.PRIOR_PLAN_SHA256,
    'prior_ledger_fingerprint':policy.PRIOR_LEDGER_FINGERPRINT,
    'max_stage_cost_micros':40000000,
    'max_stage_requests':444,
    'max_stage_runs':57,
    'max_new_requests':51,
    'max_new_runs':9,
    'extra_restarts':0,
    'data_scope':'approved normal synthetic materials to Bailian Beijing; bounded '
                 'candidate, host rubric and sanitized traces to existing ChatGPT Codex reviewers',
}
BOUND_AUTHORIZATION={
    'approved_at_utc':'2026-10-25','human_confirmation':'确认批准',
    'proposal_commit':'ce9d9a53afa86b9be71e584a4ee81325a749fab8',
    'proposal_path':'docs/GATE_A_BOUND_REFERENCE_RECOVERY_PROPOSAL.md',
    'proposal_sha256':'eab4f6a7dad3d2a26ab7d1bbc87596dbefb2719f4a81c5049db062dd2cd8387b',
    'policy_version':VERSION,**copy.deepcopy(policy.BOUND_RECOVERY),
    'version':'priority-bound-reference-authorization-v1',
    'max_stage_cost_micros':40000000,'max_stage_runs':57,
    'extra_restarts':0,'transport_retries':0,
    'data_scope':'same approved synthetic materials to Bailian Beijing and bounded '
                 'candidate, host rubric and sanitized traces to existing ChatGPT Codex reviewers',
}
BOUND_BASELINE={'runs':52,'requests':397,'occupied_micros':22225138,
                'input_tokens':2167969,'output_tokens':1187647}
AUDIT_AUTHORIZATION={
    'approved_at_utc':'2026-10-26',
    'human_confirmation':'批准方案及审核条件，按门槛连续推进（建议）',
    'proposal_commit':'a10e3f766e7130ce7f7d2f5fc9b25f1ac4194ea7',
    'proposal_path':'docs/GATE_A_AUDIT_TEXT_SEPARATION_PROPOSAL.md',
    'proposal_sha256':'d8bb438cdd1cc2dd48ac619f705c243e130e9535450907e884f8a5c21f6182e6',
    'required_review_path':'docs/reports/gate_a_audit_text_design_review.json',
    'required_review_sha256':'75473cbb32db724886e487f4b8de700b31afbc7ae208218d18fd8d48fdc59958',
    'policy_version':VERSION,**copy.deepcopy(policy.AUDIT_SUCCESSOR),
    'version':'priority-audit-text-authorization-v1',
    'max_stage_cost_micros':40000000,'extra_restarts':0,'transport_retries':0,
    'data_scope':'same approved synthetic materials to Bailian Beijing and bounded '
                 'candidate, host rubric and sanitized traces to existing ChatGPT Codex reviewers',
}
AUDIT_BASELINE={'runs':56,'requests':405,'occupied_micros':22478572,
                'input_tokens':2193086,'output_tokens':1213047}
MAPPING_AUTHORIZATION={
    'approved_at_utc':'2026-10-26',
    'human_confirmation':'批准有限窗口，按门槛连续推进（建议）',
    'proposal_commit':'2171dcd3bc5cc6e1922cdb48207bb8f909ff84d5',
    'proposal_path':'docs/GATE_A_MAPPING_FINITE_WINDOW_DECISION.md',
    'proposal_sha256':'ec1a959b94296aac8ab187aa6f7c6266daafc4332649fa3c49d1fe3a3996d20a',
    'policy_version':VERSION,**copy.deepcopy(policy.MAPPING_SUCCESSOR),
    'version':'priority-mapping-authorization-v1',
    'max_stage_cost_micros':40000000,'extra_restarts':0,'transport_retries':0,
    'data_scope':'same approved synthetic materials to Bailian Beijing and bounded '
                 'candidate, host rubric and sanitized traces to existing ChatGPT Codex reviewers',
}
MAPPING_BASELINE={'runs':57,'requests':407,'occupied_micros':22579296,
                 'input_tokens':2200092,'output_tokens':1223886}


def _authorized(ledger=None,evidence=None):
    if AUTHORIZATION is None:
        raise PermissionError('priority_paid_window_not_authorized')
    if evidence is not None and evidence!=AUTHORIZATION:
        raise PermissionError('priority_authorization_changed')
    if ledger is not None and ledger.plan.get('priority_authorization')!=AUTHORIZATION:
        raise PermissionError('priority_authorization_changed')
    if ledger is not None and 'bound_reference_recovery' in ledger.plan:
        _bound_authorized(ledger)
    if ledger is not None and 'audit_text_successor' in ledger.plan:
        _audit_authorized(ledger)
    if ledger is not None and 'mapping_successor' in ledger.plan:
        _mapping_authorized(ledger)
    if ledger is not None and 'reference_successor' in ledger.plan:
        _reference_authorized(ledger)
    if ledger is not None and 'staging_successor' in ledger.plan:
        _staging_authorized(ledger)
    if ledger is not None and 'representation_successor' in ledger.plan:
        _representation_authorized(ledger)
    if ledger is not None and 'selection_successor' in ledger.plan:
        _selection_authorized(ledger)
    if ledger is not None and 'source_edges_successor' in ledger.plan:
        _source_edges_authorized(ledger)
    if ledger is not None and plan_link.WINDOW in ledger.plan:
        _plan_link_authorized(ledger)
    if ledger is not None and incremental.WINDOW in ledger.plan:
        _plan_link_authorized(ledger, incremental)


def _bound_authorized(ledger=None,evidence=None):
    if BOUND_AUTHORIZATION is None:
        raise PermissionError('priority_bound_recovery_not_authorized')
    if evidence is not None and evidence!=BOUND_AUTHORIZATION:
        raise PermissionError('priority_bound_recovery_authorization_changed')
    if ledger is not None and ledger.plan.get('bound_reference_authorization')!=BOUND_AUTHORIZATION:
        raise PermissionError('priority_bound_recovery_authorization_changed')


def _audit_authorized(ledger=None,evidence=None):
    if AUDIT_AUTHORIZATION is None:
        raise PermissionError('priority_audit_successor_not_authorized')
    if evidence is not None and evidence!=AUDIT_AUTHORIZATION:
        raise PermissionError('priority_audit_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('audit_text_authorization')!=AUDIT_AUTHORIZATION:
        raise PermissionError('priority_audit_successor_authorization_changed')


def _mapping_authorized(ledger=None,evidence=None):
    if MAPPING_AUTHORIZATION is None:
        raise PermissionError('priority_mapping_successor_not_authorized')
    if evidence is not None and evidence!=MAPPING_AUTHORIZATION:
        raise PermissionError('priority_mapping_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('mapping_authorization')!=MAPPING_AUTHORIZATION:
        raise PermissionError('priority_mapping_successor_authorization_changed')


def _reference_authorized(ledger=None,evidence=None):
    if REFERENCE_AUTHORIZATION is None:
        raise PermissionError('priority_reference_successor_not_authorized')
    if evidence is not None and evidence!=REFERENCE_AUTHORIZATION:
        raise PermissionError('priority_reference_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('reference_authorization')!=REFERENCE_AUTHORIZATION:
        raise PermissionError('priority_reference_successor_authorization_changed')


def _staging_authorized(ledger=None,evidence=None):
    if STAGING_AUTHORIZATION is None:
        raise PermissionError('priority_staging_successor_not_authorized')
    if evidence is not None and evidence!=STAGING_AUTHORIZATION:
        raise PermissionError('priority_staging_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('staging_authorization')!=STAGING_AUTHORIZATION:
        raise PermissionError('priority_staging_successor_authorization_changed')


def _representation_authorized(ledger=None,evidence=None):
    if REPRESENTATION_AUTHORIZATION is None:
        raise PermissionError('priority_representation_successor_not_authorized')
    if evidence is not None and evidence!=REPRESENTATION_AUTHORIZATION:
        raise PermissionError('priority_representation_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('representation_authorization')!=REPRESENTATION_AUTHORIZATION:
        raise PermissionError('priority_representation_successor_authorization_changed')


def _selection_authorized(ledger=None,evidence=None):
    if SELECTION_AUTHORIZATION is None:
        raise PermissionError('priority_selection_successor_not_authorized')
    if evidence is not None and evidence!=SELECTION_AUTHORIZATION:
        raise PermissionError('priority_selection_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('selection_authorization')!=SELECTION_AUTHORIZATION:
        raise PermissionError('priority_selection_successor_authorization_changed')
    if ledger is not None and 'selection_successor' in ledger.plan:
        window = ledger.plan['selection_successor']
        _require_selection_review(window.get('launch_review'), window['bridge'])


def _source_edges_authorized(ledger=None,evidence=None):
    if SOURCE_EDGES_AUTHORIZATION is None:
        raise PermissionError('priority_source_edges_successor_not_authorized')
    if evidence is not None and evidence!=SOURCE_EDGES_AUTHORIZATION:
        raise PermissionError('priority_source_edges_successor_authorization_changed')
    if ledger is not None and ledger.plan.get('source_edges_authorization')!=SOURCE_EDGES_AUTHORIZATION:
        raise PermissionError('priority_source_edges_successor_authorization_changed')
    if ledger is not None and 'source_edges_successor' in ledger.plan:
        window = ledger.plan['source_edges_successor']
        _require_selection_review(window.get('launch_review'), window['bridge'])


def _plan_link_authorized(ledger, layer=plan_link):
    window = ledger.plan[layer.WINDOW]
    if ledger.plan.get('incremental_authorization' if layer is incremental else 'plan_link_authorization') != layer.AUTHORIZATION:
        raise PermissionError('plan_link_authorization_changed')
    _require_selection_review(window.get('launch_review'), window['bridge'])


def _require_selection_review(review, bridge):
    if (not isinstance(review, dict)
            or set(review) != {'code_sha256', 'reviewed_commit', 'review_rollout_sha256', 'paid_execution'}
            or type(review['paid_execution']) is not bool
            or not policy._hash(review['code_sha256'])
            or review['code_sha256'] != bridge.get('code_sha256')
            or not isinstance(review['reviewed_commit'], str)
            or not re.fullmatch('[0-9a-f]{40}', review['reviewed_commit'])
            or not policy._hash(review['review_rollout_sha256'])):
        raise PermissionError('selection_successor_launch_review_required')


def require_selection_execution(ledger, review=None, *, source_edges=False, plan_links=False, layer=None):
    """One spending boundary for first append, new run and new reservation.

    Read-only inspection and reuse of a settled request need no spending authority.
    Tests may replace this boundary only inside their network-disabled process.
    """
    from ada.cli_gate_a import project_root, git
    from ada.cli_gate_a_priority import implementation
    window = 'source_edges_successor' if source_edges or 'source_edges_successor' in getattr(ledger, 'plan', {}) else 'selection_successor'
    if plan_links or plan_link.WINDOW in getattr(ledger, 'plan', {}):
        window = (layer or incremental.latest(ledger.plan)).WINDOW
    if review is None:
        review = ledger.plan[window]['launch_review']
    if review.get('paid_execution') is not True:
        raise PermissionError('selection_successor_software_only')
    database = next((row[2] for row in ledger.db.execute('PRAGMA database_list') if row[1] == 'main'), '')
    if not database or Path(database).resolve() != SELECTION_LEDGER_PATH.resolve():
        raise PermissionError('selection_successor_original_ledger_required')
    roots = {ctx['store'].directory.parent.resolve()
             for ctx in getattr(ledger, '_' + window + '_contexts').values()}
    if roots != {SELECTION_RUNS_DIRECTORY.resolve()}:
        raise PermissionError('selection_successor_original_runs_required')
    changed = git(project_root(), '--no-replace-objects', 'diff', '--no-ext-diff', '--no-renames',
                  '--name-only', review['reviewed_commit']+'^{tree}', 'HEAD^{tree}', '--')
    allowed_receipt = {
        plan_link.WINDOW: plan_link.LAUNCH_RECEIPT,
        incremental.WINDOW: incremental.LAUNCH_RECEIPT,
        'source_edges_successor': 'docs/reports/gate_a_source_edges_launch_review.json',
        'selection_successor': 'docs/reports/gate_a_selection_window_review.json',
    }[window]
    if changed not in {'', allowed_receipt}:
        raise PermissionError('selection_successor_launch_tree_changed')
    if digest(implementation(project_root())) != review['code_sha256']:
        raise PermissionError('selection_successor_current_code_changed')
    # Launch with -B and a newly created, empty -X pycache_prefix directory.
    # This prevents loading an ignored cache beside the reviewed source.
    prefix = Path(sys.pycache_prefix) if sys.pycache_prefix else None
    if (not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode or prefix is None or not prefix.is_dir()
            or prefix.is_symlink() or any(prefix.iterdir())):
        raise PermissionError('selection_successor_source_import_required')


def snapshot(ledger):
    """Hash original SQLite contents without exporting response/source material."""
    body=ledger.db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0]
    hashes={};historical_tables={}
    for (name,) in ledger.db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
        quoted='"'+name.replace('"','""')+'"'
        rows=ledger.db.execute('SELECT * FROM '+quoted+' ORDER BY rowid').fetchall()
        hashes[name]=hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        rowids=[row[0] for row in ledger.db.execute('SELECT rowid FROM '+quoted+' ORDER BY rowid')]
        historical_tables[name]={'rowids':rowids,'sha256':hashes[name]}
    usage=ledger.usage()
    return {'runs':ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0],
        'requests':usage[0],'input_tokens':usage[1],'output_tokens':usage[2],'occupied_micros':usage[3],
        'plan_sha256':hashlib.sha256(body.encode()).hexdigest(),
        'ledger_fingerprint':policy.sha(hashes),'historical_tables':historical_tables,'unknowns':unknowns(ledger)}


def unknowns(ledger):
    return [dict(zip(('id','status','reserve_cost','actual_cost','error'),row)) for row in
        ledger.db.execute("SELECT id,status,reserve_cost,actual_cost,error FROM requests WHERE status='UNKNOWN' ORDER BY id")]


def upgrade_plan(previous,prior_snapshot):
    if hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()!=policy.PRIOR_PLAN_SHA256:
        raise ValueError('priority_prior_plan_changed')
    proposed=policy.proposal(prior_snapshot)
    _history_descriptor(prior_snapshot)
    value=copy.deepcopy(previous)
    value.update(version=VERSION,priority_policy=proposed,priority_authorization=copy.deepcopy(AUTHORIZATION),
        max_runs=57,max_proposals_per_run=37,max_owner_calls_per_run=4,max_tool_calls_per_run=40,
        format_repairs=0,max_input_bytes=262144,max_input_tokens=190000,
        reservation_policy='v30_all_unconsumed_priority_slots',unknown_billing_policy='retain_reservation_and_continue')
    full=policy.SCHEDULES[policy.FULL]
    limits={'calls':38,'input_tokens':sum(full)+policy.CORRECTION_CAP,'output_tokens':38*policy.OUTPUT,
        'cost_micros':sum(policy.amount(c)['cost_micros'] for c in full)+policy.amount(policy.CORRECTION_CAP)['cost_micros']}
    value['limits']={'stage':{'calls':444,'input_tokens':proposed['max_stage_input_tokens'],
        'output_tokens':proposed['max_stage_output_tokens'],'cost_micros':policy.BUDGET},
        'run':dict(limits),'requirement':dict(limits)}
    return value


def amend(ledger,new_plan,evidence):
    if plan_link.WINDOW in new_plan:
        return _amend_source_edges_successor(ledger, new_plan, evidence, plan_links=True, layer=incremental.latest(new_plan))
    if 'source_edges_successor' in new_plan:
        return _amend_source_edges_successor(ledger, new_plan, evidence)
    if 'selection_successor' in new_plan:
        return _amend_selection_successor(ledger, new_plan, evidence)
    if 'representation_successor' in new_plan:
        return _amend_representation_successor(ledger,new_plan,evidence)
    if 'staging_successor' in new_plan:
        return _amend_staging_successor(ledger,new_plan,evidence)
    if 'reference_successor' in new_plan:
        return _amend_reference_successor(ledger,new_plan,evidence)
    if 'mapping_successor' in new_plan:
        return _amend_mapping_successor(ledger,new_plan,evidence)
    if 'audit_text_successor' in new_plan:
        return _amend_audit_successor(ledger,new_plan,evidence)
    if 'bound_reference_recovery' in new_plan:
        return _amend_bound_recovery(ledger,new_plan,evidence)
    _authorized(evidence=evidence)
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();prior=snapshot(ledger)
        if new_plan!=upgrade_plan(ledger.plan,prior):raise ValueError('priority_amendment_changed')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('CREATE TABLE IF NOT EXISTS priority_admissions(kind TEXT PRIMARY KEY,body TEXT NOT NULL)')
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def upgrade_bound_recovery_plan(previous,prior_snapshot,bridge):
    """Inert append-only proposal for the exact four already-paid interfaces."""
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.BOUND_RECOVERY['prior_plan_sha256']
            or 'bound_reference_recovery' in previous
            or previous.get('version')!=VERSION
            or previous.get('priority_authorization')!=AUTHORIZATION):
        raise ValueError('priority_bound_recovery_predecessor_changed')
    _check_bound_snapshot(prior_snapshot)
    from ada.state.bound_reference_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['bound_reference_recovery']=copy.deepcopy(policy.BOUND_RECOVERY)
    value['bound_reference_recovery']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['bound_reference_authorization']=copy.deepcopy(BOUND_AUTHORIZATION)
    value['limits']['stage']['calls']=445
    return value


def _check_bound_snapshot(prior_snapshot):
    if (not isinstance(prior_snapshot,dict)
            or any(type(prior_snapshot.get(k)) is not int or prior_snapshot[k]!=v
                   for k,v in BOUND_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.BOUND_RECOVERY['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.BOUND_RECOVERY['prior_ledger_fingerprint']):
        raise ValueError('priority_bound_recovery_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)


def _amend_bound_recovery(ledger,new_plan,evidence):
    _authorized(ledger);_bound_authorized(evidence=evidence)
    from ada.state.bound_reference_bridge import verify_bridge
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();verify_history(ledger);prior=snapshot(ledger)
        bridge=new_plan.get('bound_reference_recovery',{}).get('bridge')
        if new_plan!=upgrade_bound_recovery_plan(ledger.plan,prior,bridge):
            raise ValueError('priority_bound_recovery_amendment_changed')
        verify_bridge(ledger,bridge)
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def _check_audit_snapshot(prior_snapshot):
    if (not isinstance(prior_snapshot,dict)
            or any(type(prior_snapshot.get(k)) is not int or prior_snapshot[k]!=v
                   for k,v in AUDIT_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.AUDIT_SUCCESSOR['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.AUDIT_SUCCESSOR['prior_ledger_fingerprint']):
        raise ValueError('priority_audit_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)


def upgrade_audit_successor_plan(previous,prior_snapshot,bridge):
    """Exact, inert successor proposal; old qualification is never rewritten."""
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.AUDIT_SUCCESSOR['prior_plan_sha256']
            or 'audit_text_successor' in previous
            or previous.get('version')!=VERSION
            or previous.get('priority_authorization')!=AUTHORIZATION
            or previous.get('bound_reference_authorization')!=BOUND_AUTHORIZATION
            or not policy.bound_recovery(previous.get('priority_policy'))):
        raise ValueError('priority_audit_successor_predecessor_changed')
    _check_audit_snapshot(prior_snapshot)
    from ada.state.audit_text_successor_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['audit_text_successor']=copy.deepcopy(policy.AUDIT_SUCCESSOR)
    value['audit_text_successor']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['audit_text_authorization']=copy.deepcopy(AUDIT_AUTHORIZATION)
    value['limits']['stage']['calls']=policy.AUDIT_SUCCESSOR['max_stage_requests']
    value['max_runs']=policy.AUDIT_SUCCESSOR['max_stage_runs']
    return value


def _amend_audit_successor(ledger,new_plan,evidence):
    _authorized(ledger);_audit_authorized(evidence=evidence)
    from ada.state.audit_text_successor_bridge import verify_bridge
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();verify_history(ledger);prior=snapshot(ledger)
        bridge=new_plan.get('audit_text_successor',{}).get('bridge')
        if new_plan!=upgrade_audit_successor_plan(ledger.plan,prior,bridge):
            raise ValueError('priority_audit_successor_amendment_changed')
        verify_bridge(ledger,bridge)
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_audit_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def _check_mapping_snapshot(prior_snapshot):
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int
                   for k,v in MAPPING_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.MAPPING_SUCCESSOR['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.MAPPING_SUCCESSOR['prior_ledger_fingerprint']):
        raise ValueError('priority_mapping_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)


def upgrade_mapping_successor_plan(previous,prior_snapshot,bridge):
    """Append one approved pair of runs; retain both failed qualifications."""
    _mapping_authorized()
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.MAPPING_SUCCESSOR['prior_plan_sha256']
            or 'mapping_successor' in previous or previous.get('version')!=VERSION
            or previous.get('priority_authorization')!=AUTHORIZATION
            or previous.get('bound_reference_authorization')!=BOUND_AUTHORIZATION
            or previous.get('audit_text_authorization')!=AUDIT_AUTHORIZATION
            or not policy.bound_recovery(previous.get('priority_policy'))
            or not policy.audit_successor(previous.get('priority_policy'))):
        raise ValueError('priority_mapping_successor_predecessor_changed')
    _check_mapping_snapshot(prior_snapshot)
    from ada.state.mapping_successor_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['mapping_successor']=copy.deepcopy(policy.MAPPING_SUCCESSOR)
    value['mapping_successor']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['mapping_authorization']=copy.deepcopy(MAPPING_AUTHORIZATION)
    value['limits']['stage']['calls']=policy.MAPPING_SUCCESSOR['max_stage_requests']
    value['max_runs']=policy.MAPPING_SUCCESSOR['max_stage_runs']
    return value


def _amend_mapping_successor(ledger,new_plan,evidence):
    _authorized(ledger);_mapping_authorized(evidence=evidence)
    from ada.state.mapping_successor_bridge import verify_bridge
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();verify_history(ledger);prior=snapshot(ledger)
        bridge=new_plan.get('mapping_successor',{}).get('bridge')
        if new_plan!=upgrade_mapping_successor_plan(ledger.plan,prior,bridge):
            raise ValueError('priority_mapping_successor_amendment_changed')
        verify_bridge(ledger,bridge)
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_mapping_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def _check_reference_snapshot(prior_snapshot):
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int
                   for k,v in REFERENCE_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.REFERENCE_SUCCESSOR['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.REFERENCE_SUCCESSOR['prior_ledger_fingerprint']):
        raise ValueError('priority_reference_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)


def upgrade_reference_successor_plan(previous,prior_snapshot,bridge):
    """Append one approved pair of runs; retain every prior failed qualification."""
    _reference_authorized()
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.REFERENCE_SUCCESSOR['prior_plan_sha256']
            or 'reference_successor' in previous or previous.get('version')!=VERSION
            or previous.get('priority_authorization')!=AUTHORIZATION
            or previous.get('bound_reference_authorization')!=BOUND_AUTHORIZATION
            or previous.get('audit_text_authorization')!=AUDIT_AUTHORIZATION
            or previous.get('mapping_authorization')!=MAPPING_AUTHORIZATION
            or not policy.bound_recovery(previous.get('priority_policy'))
            or not policy.audit_successor(previous.get('priority_policy'))
            or not policy.mapping_successor(previous.get('priority_policy'))):
        raise ValueError('priority_reference_successor_predecessor_changed')
    _check_reference_snapshot(prior_snapshot)
    from ada.state.reference_successor_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['reference_successor']=copy.deepcopy(policy.REFERENCE_SUCCESSOR)
    value['reference_successor']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['reference_authorization']=copy.deepcopy(REFERENCE_AUTHORIZATION)
    value['limits']['stage']['calls']=policy.REFERENCE_SUCCESSOR['max_stage_requests']
    value['max_runs']=policy.REFERENCE_SUCCESSOR['max_stage_runs']
    value['max_input_tokens']=policy.REFERENCE_CORRECTION_CAP
    for scope in ('run','requirement'):
        value['limits'][scope]['input_tokens']+=policy.REFERENCE_CORRECTION_CAP-policy.CORRECTION_CAP
        value['limits'][scope]['cost_micros']+=(policy.REFERENCE_CORRECTION_CAP-policy.CORRECTION_CAP)*2
    return value


def _amend_reference_successor(ledger,new_plan,evidence):
    _authorized(ledger);_reference_authorized(evidence=evidence)
    from ada.state.reference_successor_bridge import verify_bridge
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();verify_history(ledger);prior=snapshot(ledger)
        bridge=new_plan.get('reference_successor',{}).get('bridge')
        if new_plan!=upgrade_reference_successor_plan(ledger.plan,prior,bridge):
            raise ValueError('priority_reference_successor_amendment_changed')
        verify_bridge(ledger,bridge)
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_reference_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def _check_staging_snapshot(prior_snapshot):
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int
                   for k,v in STAGING_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.STAGING_SUCCESSOR['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.STAGING_SUCCESSOR['prior_ledger_fingerprint']):
        raise ValueError('priority_staging_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)


def upgrade_staging_successor_plan(previous,prior_snapshot,bridge):
    """Append one approved pair of runs; retain every prior failed qualification."""
    _staging_authorized()
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.STAGING_SUCCESSOR['prior_plan_sha256']
            or 'staging_successor' in previous or previous.get('version')!=VERSION
            or previous.get('priority_authorization')!=AUTHORIZATION
            or previous.get('bound_reference_authorization')!=BOUND_AUTHORIZATION
            or previous.get('audit_text_authorization')!=AUDIT_AUTHORIZATION
            or previous.get('mapping_authorization')!=MAPPING_AUTHORIZATION
            or not policy.bound_recovery(previous.get('priority_policy'))
            or not policy.audit_successor(previous.get('priority_policy'))
            or not policy.mapping_successor(previous.get('priority_policy'))
            or previous.get('reference_authorization')!=REFERENCE_AUTHORIZATION
            or not policy.reference_successor(previous.get('priority_policy'))):
        raise ValueError('priority_staging_successor_predecessor_changed')
    _check_staging_snapshot(prior_snapshot)
    from ada.state.staging_successor_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['staging_successor']=copy.deepcopy(policy.STAGING_SUCCESSOR)
    value['staging_successor']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['staging_authorization']=copy.deepcopy(STAGING_AUTHORIZATION)
    for key in ('max_stage_input_tokens','max_stage_output_tokens'):
        value['priority_policy'][key]=policy.STAGING_SUCCESSOR[key]
    value['limits']['stage']={'calls':462,'input_tokens':8740410,
        'output_tokens':1827160,'cost_micros':41000000}
    value['max_runs']=61
    value['max_proposals_per_run']=38
    caps=policy.STAGING_SCHEDULES[policy.FULL]+(policy.REFERENCE_CORRECTION_CAP,)
    for scope in ('run','requirement'):
        value['limits'][scope]={'calls':39,'input_tokens':sum(caps),'output_tokens':39*policy.OUTPUT,
            'cost_micros':sum(policy.amount(cap)['cost_micros'] for cap in caps)}
    return value


def _amend_staging_successor(ledger,new_plan,evidence):
    _authorized(ledger);_staging_authorized(evidence=evidence)
    from ada.state.staging_successor_bridge import verify_bridge
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();verify_history(ledger);prior=snapshot(ledger)
        bridge=new_plan.get('staging_successor',{}).get('bridge')
        if new_plan!=upgrade_staging_successor_plan(ledger.plan,prior,bridge):
            raise ValueError('priority_staging_successor_amendment_changed')
        verify_bridge(ledger,bridge)
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_staging_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def upgrade_representation_successor_plan(previous,prior_snapshot,bridge):
    """Only accounting/authorization changes; preserve the six-step contract."""
    _representation_authorized()
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.REPRESENTATION_SUCCESSOR['prior_plan_sha256']
            or 'representation_successor' in previous or previous.get('version')!=VERSION
            or previous.get('staging_authorization')!=STAGING_AUTHORIZATION
            or not policy.staging_successor(previous.get('priority_policy'))):
        raise ValueError('priority_representation_successor_predecessor_changed')
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int
                   for k,v in REPRESENTATION_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.REPRESENTATION_SUCCESSOR['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.REPRESENTATION_SUCCESSOR['prior_ledger_fingerprint']):
        raise ValueError('priority_representation_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)
    from ada.state.representation_successor_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['representation_successor']=copy.deepcopy(policy.REPRESENTATION_SUCCESSOR)
    value['representation_successor']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['representation_authorization']=copy.deepcopy(REPRESENTATION_AUTHORIZATION)
    for key in ('max_stage_input_tokens','max_stage_output_tokens'):
        value['priority_policy'][key]=policy.REPRESENTATION_SUCCESSOR[key]
    value['limits']['stage']={'calls':468,'input_tokens':8767170,
        'output_tokens':1848002,'cost_micros':41000000}
    value['max_runs']=62
    return value


def _amend_representation_successor(ledger,new_plan,evidence):
    _authorized(ledger);_representation_authorized(evidence=evidence)
    from ada.state.representation_successor_bridge import verify_bridge
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();verify_history(ledger);prior=snapshot(ledger)
        bridge=new_plan.get('representation_successor',{}).get('bridge')
        if new_plan!=upgrade_representation_successor_plan(ledger.plan,prior,bridge):
            raise ValueError('priority_representation_successor_amendment_changed')
        verify_bridge(ledger,bridge)
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_representation_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def upgrade_selection_successor_plan(previous,prior_snapshot,bridge,launch_review=None):
    """Only accounting/authorization changes; preserve the six-step contract."""
    _selection_authorized()
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=policy.SELECTION_SUCCESSOR['prior_plan_sha256']
            or 'selection_successor' in previous or previous.get('version')!=VERSION
            or previous.get('representation_authorization')!=REPRESENTATION_AUTHORIZATION
            or not policy.representation_successor(previous.get('priority_policy'))):
        raise ValueError('priority_selection_successor_predecessor_changed')
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int
                   for k,v in SELECTION_BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=policy.SELECTION_SUCCESSOR['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=policy.SELECTION_SUCCESSOR['prior_ledger_fingerprint']):
        raise ValueError('priority_selection_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)
    from ada.state.selection_successor_bridge import validate_bridge_shape
    validate_bridge_shape(bridge)
    if launch_review is not None:
        _require_selection_review(launch_review, bridge)
    value=copy.deepcopy(previous)
    value['priority_policy']['selection_successor']=copy.deepcopy(policy.SELECTION_SUCCESSOR)
    value['selection_successor']={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value['selection_successor']['launch_review'] = copy.deepcopy(launch_review)
    value['selection_authorization']=copy.deepcopy(SELECTION_AUTHORIZATION)
    for key in ('max_stage_input_tokens','max_stage_output_tokens'):
        value['priority_policy'][key]=policy.SELECTION_SUCCESSOR[key]
    value['limits']['stage']={'calls':469,'input_tokens':8769776,
        'output_tokens':1854592,'cost_micros':41000000}
    value['max_runs']=63
    return value


def _amend_selection_successor(ledger,new_plan,evidence):
    if evidence != SELECTION_AUTHORIZATION:
        raise PermissionError('priority_selection_successor_authorization_changed')
    _authorized(ledger);_selection_authorized(evidence=evidence)
    from ada.cli_gate_a import project_root
    from ada.cli_gate_a_priority import require_selection_review, validate_freeze
    from ada.state.selection_successor_bridge import bind, verify_bridge
    bridge = new_plan.get('selection_successor', {}).get('bridge', {})
    with ledger.sender_guard(),ledger.transaction():
        _checked(ledger);prior=snapshot(ledger)
        verify_bridge(ledger,bridge)
        freeze = ledger._selection_successor_freeze
        if 'selection_successor' not in freeze:
            raise ValueError('selection_successor_host_binding_required')
        validate_freeze(project_root(), freeze)
        if json.dumps(freeze['selection_successor']['prior_snapshot'],sort_keys=True) != json.dumps(prior,sort_keys=True):
            raise ValueError('selection_successor_frozen_ledger_changed')
        # Only the first append needs a fresh binding; regular request checks
        # reuse the committed witness and the existing historical checks.
        rebuilt = bind(ledger, freeze, ledger._selection_successor_contexts)
        if json.dumps(rebuilt,sort_keys=True) != json.dumps(bridge,sort_keys=True):
            raise ValueError('selection_successor_host_binding_changed')
        require_selection_credential(expected_config(policy.SCHEDULES[policy.QUALIFICATION][0])['credential_ref'])
        launch_review = require_selection_review(project_root(), ledger._selection_successor_freeze['code'])
        require_selection_execution(ledger, launch_review)
        expected = upgrade_selection_successor_plan(ledger.plan,prior,rebuilt,launch_review)
        if json.dumps(new_plan,sort_keys=True)!=json.dumps(expected,sort_keys=True):
            raise ValueError('priority_selection_successor_amendment_changed')
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_selection_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def upgrade_source_edges_successor_plan(previous,prior_snapshot,bridge,launch_review=None,*,plan_links=False,layer=plan_link):
    """Only accounting/authorization changes; preserve the six-step contract."""
    descriptor = layer.POLICY if plan_links else policy.SOURCE_EDGES_SUCCESSOR
    window = layer.WINDOW if plan_links else 'source_edges_successor'
    authorization = layer.AUTHORIZATION if plan_links else SOURCE_EDGES_AUTHORIZATION
    auth_key = 'plan_link_authorization' if plan_links else 'source_edges_authorization'
    previous_auth = ('source_edges_authorization', SOURCE_EDGES_AUTHORIZATION) if plan_links else ('selection_authorization', SELECTION_AUTHORIZATION)
    if layer is incremental:
        auth_key = incremental.AUTH_KEY
        previous_auth = ('plan_link_authorization', plan_link.AUTHORIZATION)
    baseline = layer.BASELINE if plan_links else SOURCE_EDGES_BASELINE
    _source_edges_authorized()
    if (hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()
            !=descriptor['prior_plan_sha256']
            or window in previous or previous.get('version')!=VERSION
            or previous.get(previous_auth[0]) != previous_auth[1]
            or not policy.selection_successor(previous.get('priority_policy'))):
        raise ValueError('priority_source_edges_successor_predecessor_changed')
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int
                   for k,v in baseline.items())
            or prior_snapshot.get('plan_sha256')!=descriptor['prior_plan_sha256']
            or prior_snapshot.get('ledger_fingerprint')!=descriptor['prior_ledger_fingerprint']):
        raise ValueError('priority_source_edges_successor_baseline_changed')
    policy.check_unknowns(prior_snapshot.get('unknowns'));_history_descriptor(prior_snapshot)
    from ada.state.source_edges_successor_bridge import validate_bridge_shape
    (layer.validate_bridge_shape if plan_links else validate_bridge_shape)(bridge)
    if launch_review is not None:
        _require_selection_review(launch_review, bridge)
    value=copy.deepcopy(previous)
    value['priority_policy'][window]=copy.deepcopy(descriptor)
    value[window]={'baseline':copy.deepcopy(prior_snapshot),'bridge':copy.deepcopy(bridge)}
    value[window]['launch_review'] = copy.deepcopy(launch_review)
    value[auth_key]=copy.deepcopy(authorization)
    for key in ('max_stage_input_tokens','max_stage_output_tokens'):
        value['priority_policy'][key]=descriptor[key]
    value['limits']['stage']={'calls':descriptor['max_stage_requests'], 'input_tokens':descriptor['max_stage_input_tokens'],
        'output_tokens':descriptor['max_stage_output_tokens'], 'cost_micros':descriptor['max_stage_cost_micros']}
    value['max_runs']=descriptor['max_stage_runs']
    return value


def _amend_source_edges_successor(ledger,new_plan,evidence,*,plan_links=False,layer=plan_link):
    window = layer.WINDOW if plan_links else 'source_edges_successor'
    authority = layer.AUTHORIZATION if plan_links else SOURCE_EDGES_AUTHORIZATION
    if evidence != authority:
        raise PermissionError('priority_source_edges_successor_authorization_changed')
    _authorized(ledger)
    from ada.cli_gate_a import project_root
    from ada.cli_gate_a_priority import require_selection_review, validate_freeze
    from ada.state.source_edges_successor_bridge import bind, verify_bridge
    if plan_links:
        bind, verify_bridge = layer.bind, layer.verify_bridge
    bridge = new_plan.get(window, {}).get('bridge', {})
    with ledger.sender_guard(),ledger.transaction():
        _checked(ledger);prior=snapshot(ledger)
        verify_bridge(ledger,bridge)
        freeze = getattr(ledger, '_' + window + '_freeze')
        if window not in freeze:
            raise ValueError('source_edges_successor_host_binding_required')
        validate_freeze(project_root(), freeze)
        if json.dumps(freeze[window]['prior_snapshot'],sort_keys=True) != json.dumps(prior,sort_keys=True):
            raise ValueError('source_edges_successor_frozen_ledger_changed')
        # Only the first append needs a fresh binding; regular request checks
        # reuse the committed witness and the existing historical checks.
        rebuilt = bind(ledger, freeze, getattr(ledger, '_' + window + '_contexts'))
        if json.dumps(rebuilt,sort_keys=True) != json.dumps(bridge,sort_keys=True):
            raise ValueError('source_edges_successor_host_binding_changed')
        require_selection_credential(expected_config(policy.SCHEDULES[policy.QUALIFICATION][0])['credential_ref'])
        launch_review = require_selection_review(project_root(), freeze['code'], source_edges=True, freeze=freeze)
        require_selection_execution(ledger, launch_review, source_edges=True, plan_links=plan_links, layer=layer)
        expected = upgrade_source_edges_successor_plan(ledger.plan,prior,rebuilt,launch_review,plan_links=plan_links,layer=layer)
        if json.dumps(new_plan,sort_keys=True)!=json.dumps(expected,sort_keys=True):
            raise ValueError('priority_source_edges_successor_amendment_changed')
        if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
            raise ValueError('priority_source_edges_successor_old_qualification_admission')
        old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def _history_descriptor(baseline):
    tables=baseline.get('historical_tables')
    if (not isinstance(tables,dict) or not {'plan','plan_amendments','requests','runs'}<=set(tables)
            or any(not isinstance(name,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',name)
                or not isinstance(value,dict) or set(value)!={'rowids','sha256'}
                or not isinstance(value['rowids'],list)
                or any(type(i) is not int for i in value['rowids'])
                or value['rowids']!=sorted(set(value['rowids']))
                or not policy._hash(value['sha256']) for name,value in tables.items())
            or policy.sha({name:value['sha256'] for name,value in tables.items()})!=baseline['ledger_fingerprint']):
        raise ValueError('priority_historical_descriptor_invalid')
    return tables


def verify_history(ledger):
    """Recompute every pre-window row; new append-only rows are excluded.

    The plan row is the one intentional replacement: its old contents must be
    preserved by the exact v30 amendment record, whose predecessor hash is pinned.
    """
    history_plan=ledger.plan
    for layer in (incremental, plan_link):
        if layer.WINDOW not in history_plan:
            continue
        _plan_link_authorized(ledger, layer)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=layer.AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=layer.POLICY['prior_plan_sha256']):
            raise ValueError('plan_link_amendment_changed')
        baseline=history_plan[layer.WINDOW]['baseline']
        bridge=history_plan[layer.WINDOW]['bridge']
        if history_plan!=upgrade_source_edges_successor_plan(
                json.loads(prior[0][0]),baseline,bridge,history_plan[layer.WINDOW]['launch_review'],plan_links=True, layer=layer):
            raise ValueError('plan_link_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'source_edges_successor' in history_plan:
        _source_edges_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=SOURCE_EDGES_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.SOURCE_EDGES_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_source_edges_successor_amendment_changed')
        baseline=history_plan['source_edges_successor']['baseline']
        bridge=history_plan['source_edges_successor']['bridge']
        if history_plan!=upgrade_source_edges_successor_plan(
                json.loads(prior[0][0]),baseline,bridge,history_plan['source_edges_successor']['launch_review']):
            raise ValueError('priority_source_edges_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'selection_successor' in history_plan:
        _selection_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=SELECTION_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.SELECTION_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_selection_successor_amendment_changed')
        baseline=history_plan['selection_successor']['baseline']
        bridge=history_plan['selection_successor']['bridge']
        if history_plan!=upgrade_selection_successor_plan(
                json.loads(prior[0][0]),baseline,bridge,history_plan['selection_successor']['launch_review']):
            raise ValueError('priority_selection_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'representation_successor' in history_plan:
        _representation_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=REPRESENTATION_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.REPRESENTATION_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_representation_successor_amendment_changed')
        baseline=history_plan['representation_successor']['baseline']
        bridge=history_plan['representation_successor']['bridge']
        if history_plan!=upgrade_representation_successor_plan(json.loads(prior[0][0]),baseline,bridge):
            raise ValueError('priority_representation_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'staging_successor' in history_plan:
        _staging_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=STAGING_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.STAGING_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_staging_successor_amendment_changed')
        baseline=history_plan['staging_successor']['baseline']
        bridge=history_plan['staging_successor']['bridge']
        if history_plan!=upgrade_staging_successor_plan(json.loads(prior[0][0]),baseline,bridge):
            raise ValueError('priority_staging_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'reference_successor' in history_plan:
        _reference_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=REFERENCE_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.REFERENCE_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_reference_successor_amendment_changed')
        baseline=history_plan['reference_successor']['baseline']
        bridge=history_plan['reference_successor']['bridge']
        if history_plan!=upgrade_reference_successor_plan(json.loads(prior[0][0]),baseline,bridge):
            raise ValueError('priority_reference_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'mapping_successor' in history_plan:
        _mapping_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=MAPPING_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.MAPPING_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_mapping_successor_amendment_changed')
        baseline=history_plan['mapping_successor']['baseline']
        bridge=history_plan['mapping_successor']['bridge']
        if history_plan!=upgrade_mapping_successor_plan(json.loads(prior[0][0]),baseline,bridge):
            raise ValueError('priority_mapping_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'audit_text_successor' in history_plan:
        _audit_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=AUDIT_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.AUDIT_SUCCESSOR['prior_plan_sha256']):
            raise ValueError('priority_audit_successor_amendment_changed')
        baseline=history_plan['audit_text_successor']['baseline']
        bridge=history_plan['audit_text_successor']['bridge']
        if history_plan!=upgrade_audit_successor_plan(json.loads(prior[0][0]),baseline,bridge):
            raise ValueError('priority_audit_successor_plan_changed')
        _verify_snapshot_rows(ledger,baseline,prior[0][0])
        history_plan=json.loads(prior[0][0])
    if 'bound_reference_recovery' in history_plan:
        _bound_authorized(ledger)
        prior=ledger.db.execute('SELECT previous_plan,evidence FROM plan_amendments WHERE new_plan=?',
            (json.dumps(history_plan,sort_keys=True),)).fetchall()
        if (len(prior)!=1 or json.loads(prior[0][1])!=BOUND_AUTHORIZATION
                or hashlib.sha256(prior[0][0].encode()).hexdigest()!=policy.BOUND_RECOVERY['prior_plan_sha256']):
            raise ValueError('priority_bound_recovery_amendment_changed')
        baseline=history_plan['bound_reference_recovery']['baseline']
        bridge=history_plan['bound_reference_recovery']['bridge']
        if history_plan!=upgrade_bound_recovery_plan(json.loads(prior[0][0]),baseline,bridge):
            raise ValueError('priority_bound_recovery_plan_changed')
        _verify_snapshot_rows(ledger,history_plan['bound_reference_recovery']['baseline'],prior[0][0])
        history_plan=json.loads(prior[0][0])
    baseline=history_plan.get('priority_policy',{}).get('baseline',{})
    amendments=ledger.db.execute('SELECT previous_plan FROM plan_amendments WHERE new_plan=?',
        (json.dumps(history_plan,sort_keys=True),)).fetchall()
    if len(amendments)!=1 or hashlib.sha256(amendments[0][0].encode()).hexdigest()!=baseline['plan_sha256']:
        raise ValueError('priority_historical_amendment_changed')
    return _verify_snapshot_rows(ledger,baseline,amendments[0][0])


def _verify_snapshot_rows(ledger,baseline,previous_plan_body):
    tables=_history_descriptor(baseline)
    hashes={}
    for name,value in tables.items():
        quoted='"'+name+'"';maximum=max(value['rowids'],default=0)
        if name=='plan':
            if value['rowids']!=[1]:raise ValueError('priority_historical_plan_changed')
            rows=[(1,previous_plan_body)]
        else:
            current=ledger.db.execute('SELECT rowid,* FROM '+quoted+' WHERE rowid<=? ORDER BY rowid',(maximum,)).fetchall()
            if [row[0] for row in current]!=value['rowids']:
                raise ValueError('priority_historical_rows_changed')
            rows=[tuple(row[1:]) for row in current]
        hashes[name]=hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if hashes[name]!=value['sha256']:raise ValueError('priority_historical_content_changed')
    fingerprint=policy.sha(hashes)
    if fingerprint!=baseline['ledger_fingerprint']:raise ValueError('priority_historical_fingerprint_changed')
    return baseline['plan_sha256'],fingerprint


def expected_config(cap):
    from ada.state.relation_budget import expected_config as prior_config
    policy.amount(cap)
    # Provider settings stay frozen; the current run policy, not this factory,
    # grants the exact bound 21k child or the approved new 200k correction slot.
    inherited_cap=(20000 if cap==policy.BOUND_CORRECTION_CAP else
                   policy.CORRECTION_CAP if cap in {policy.REFERENCE_CORRECTION_CAP, incremental.CORRECTION_CAP} else cap)
    return dict(prior_config(inherited_cap),
                version=VERSION,max_input_tokens=cap)


def bind_run_store(ledger,store):
    """Host-only binding to the existing run journal; no new correction registry."""
    if not ledger.db.execute('SELECT 1 FROM runs WHERE id=?',(store.run_id,)).fetchone():
        raise ValueError('run_unregistered')
    stores=getattr(ledger,'_priority_run_stores',{});stores[store.run_id]=store
    ledger._priority_run_stores=stores


def _claim(ledger,run_id):
    store=getattr(ledger,'_priority_run_stores',{}).get(run_id)
    if store is None:return None
    from ada.state.contract_repair_session import SESSION_KEY,_check_session
    state=store.load();session=state.get(SESSION_KEY) if state else None
    if session is None:return None
    expected={k:v for k,v in session.items() if k not in {'claim_event_id','rejection_event_id'}}
    _check_session(store,state,expected)
    parent=ledger.request(expected.get('parent_request_id'))
    if (expected.get('origin')!='host.contract_repair_session.v1'
            or not parent or parent['run_id']!=run_id or parent['status']!='SETTLED'
            or digest(parent)!=expected.get('parent_row_sha256')
            or expected.get('repair_request_id')!=parent['id']+':contract:1'
            or not policy._hash(expected.get('repair_payload_sha256'))):
        raise ValueError('priority_correction_claim_changed')
    return expected


def _validated_correction(ledger,run_id,claim,child):
    """Billing settlement is not the host's final contract-validation outcome."""
    from ada.adapters.contract_repair import RepairPlan,validate_replacement
    from ada.state.contract_repair_session import OUTCOME_KEY
    store=getattr(ledger,'_priority_run_stores',{}).get(run_id)
    if store is None or child['status']!='SETTLED' or child.get('error') is not None:return False
    events=store.events();state=store.load()
    if any(e['kind']=='contract_repair_stopped' and e['payload'].get('terminal')
            for e in events):return False
    results=[e['payload'] for e in events if e['kind']=='contract_repair_validated']
    receipt=state.get(OUTCOME_KEY)
    if len(results)!=1 or not isinstance(receipt,dict) or results[0]!=receipt:return False
    parent=ledger.request(claim['parent_request_id'])
    expected={'origin':'host.contract_repair_session.v1','version':'contract-repair-session-v1',
        'run_id':run_id,'parent_request_id':parent['id'],'repair_request_id':child['id'],
        'parent_raw_sha256':hashlib.sha256(parent['response'].encode()).hexdigest(),
        'repair_raw_sha256':hashlib.sha256(child['response'].encode()).hexdigest(),
        'repair_payload_sha256':child['projection'],'plan_sha256':claim['plan']['plan_sha256'],
        'business_checkpoint_sha256':claim['business_checkpoint_sha256'],'formal_acceptance':False,
        'input_tokens':child['actual_input'],'output_tokens':child['actual_output'],
        'estimated_cost_micros':child['actual_cost']}
    if digest({k:receipt.get(k) for k in expected})!=digest(expected) or set(receipt)!=set(expected)|{'candidate_sha256'}:
        return False
    try:
        plan=RepairPlan(**claim['plan'])
        if digest(json.loads(plan.candidate_json))!=digest(json.loads(parent['response'])):return False
        candidate=validate_replacement(plan,child['response'],claim=claim['claim'],
            current_snapshot_sha256=plan.snapshot_sha256,full_validate=lambda value:[])
    except (ValueError,TypeError,KeyError):return False
    return receipt['candidate_sha256']==digest(candidate)


def _manifest(ledger,run_id):
    row=ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(run_id,)).fetchone()
    if not row:raise ValueError('run_unregistered')
    return json.loads(row[0])


def retired_run_ids(ledger):
    """Historical identities are readable, but have no remaining send slots."""
    successor=(ledger.plan.get(incremental.WINDOW) or ledger.plan.get(plan_link.WINDOW) or ledger.plan.get('source_edges_successor') or ledger.plan.get('selection_successor') or ledger.plan.get('representation_successor') or ledger.plan.get('staging_successor') or ledger.plan.get('reference_successor') or ledger.plan.get('mapping_successor')
               or ledger.plan.get('audit_text_successor'))
    return frozenset(successor['bridge']['preserved_manifests']) if successor else frozenset()


def active_records(ledger):
    """Keep the failed qualification in accounting, not in active admission."""
    return [item for item in records(ledger)
            if item['unit'] not in {policy.RETIRED_QUALIFICATION,policy.MAPPING_RETIRED_QUALIFICATION,policy.REFERENCE_RETIRED_QUALIFICATION,policy.STAGING_RETIRED_QUALIFICATION,policy.REPRESENTATION_RETIRED_QUALIFICATION,policy.SELECTION_RETIRED_QUALIFICATION,policy.SOURCE_EDGES_RETIRED_QUALIFICATION,plan_link.RETIRED,incremental.RETIRED}]


def _unit(ledger,manifest,run_id=None):
    edged=ledger.plan.get('source_edges_successor')
    selected=ledger.plan.get('selection_successor')
    represented=ledger.plan.get('representation_successor')
    if 'relation_representation' in manifest and not represented:
        raise ValueError('priority_relation_representation_paid_window_not_authorized')
    if 'normal_source_review' in manifest and not represented:
        raise ValueError('priority_normal_source_review_paid_window_not_authorized')
    staged=ledger.plan.get('staging_successor')
    if manifest.get('relation_reasoning')=='relation-reasoning-v3' and not staged:
        raise ValueError('priority_staged_window_not_authorized')
    unit=manifest.get('budget_window')
    same_plan=manifest.get('plan')==ledger.plan
    reference=ledger.plan.get('reference_successor')
    mapping=ledger.plan.get('mapping_successor')
    successor=ledger.plan.get(incremental.WINDOW) or ledger.plan.get(plan_link.WINDOW) or edged or selected or represented or staged or reference or mapping or ledger.plan.get('audit_text_successor')
    historical=False
    expected_sources = policy.SOURCE_EDGES_SUCCESSOR
    if incremental.WINDOW in ledger.plan:
        expected_sources = dict(expected_sources, relation_representation=incremental.REPRESENTATION)
    if successor:
        bridge=successor['bridge']
        historical=(run_id is not None and bridge['preserved_manifests'].get(run_id)==digest(manifest))
        if historical:
            same_plan=True
        elif edged and any(manifest.get(key) != expected_sources[key]
                              for key in ('relation_reasoning', 'normal_source_review', 'relation_representation')):
            raise ValueError('priority_source_edges_manifest_changed')
        elif selected and not edged and any(manifest.get(key) != policy.SELECTION_SUCCESSOR[key]
                              for key in ('relation_reasoning', 'normal_source_review', 'relation_representation')):
            raise ValueError('priority_selection_manifest_changed')
        elif represented and not selected and any(manifest.get(key)!=policy.REPRESENTATION_SUCCESSOR[key]
                                 for key in ('relation_reasoning','normal_source_review','relation_representation')):
            raise ValueError('priority_representation_manifest_changed')
        elif staged and manifest.get('relation_reasoning')!='relation-reasoning-v3':
            raise ValueError('priority_staging_manifest_changed')
        elif reference and manifest.get('reference_policy')!=policy.REFERENCE_SUCCESSOR['reference_policy']:
            raise ValueError('priority_reference_successor_manifest_changed')
        elif mapping and manifest.get('mapping_policy')!=policy.MAPPING_SUCCESSOR['mapping_policy']:
            raise ValueError('priority_mapping_successor_manifest_changed')
        elif (manifest.get('audit_policy')!=policy.AUDIT_SUCCESSOR['audit_policy']
                or unit not in {policy.QUALIFICATION,policy.FULL}
                or manifest.get('priority_workflow_freeze')!=bridge['current_workflow_freeze']):
            raise ValueError('priority_audit_successor_manifest_changed')
    recovery=ledger.plan.get('bound_reference_recovery')
    if not same_plan and recovery and not successor:
        bridge=recovery['bridge'];preserved=bridge['preserved_manifests']
        allowed=(preserved.get(run_id)==digest(manifest) if run_id is not None
                 else digest(manifest) in preserved.values())
        same_plan=(allowed and unit in policy.COMPATIBILITY[:4]
            and hashlib.sha256(json.dumps(manifest.get('plan'),sort_keys=True).encode()).hexdigest()
                ==policy.BOUND_RECOVERY['prior_plan_sha256'])
    if (unit not in policy.UNITS or not same_plan
            or manifest.get('model_config')!=expected_config(policy.SCHEDULES[unit][0])
            or not policy._hash(manifest.get('priority_workflow_freeze'))
            or manifest.get('candidate_lineage')):
        raise ValueError('priority_run_manifest_changed')
    if unit==policy.FULL and (manifest.get('gate_a_delivery')!='gate-a-delivery-v1'
            or manifest.get('relation_reasoning')!=('relation-reasoning-v3' if staged and not historical else 'relation-reasoning-v2')
            or manifest.get('validation_scope')!={'deep_clause_ids':['S1','S2']}
            or manifest.get('reference_delivery',{}).get('arm')!='B'
            or manifest.get('execute_approved_plan') is not True
            or manifest.get('independent_acceptance_required') is not True):
        raise ValueError('priority_full_route_required')
    return unit


def _frozen_pricing(ledger,unit,request,prefix):
    """Check a persisted slot without requiring later host outcomes to exist."""
    correction=request['id'].endswith(':contract:1')
    role='owner' if request['role']=='planning_owner' else request['role']
    cap=policy.request_caps(unit,sum(item['kind']=='ordinary' for item in prefix),
        kind='correction' if correction else 'ordinary',role=role,
        owner_requests=sum(item['role']=='owner' for item in prefix),plan=ledger.plan.get('priority_policy'))
    saved=ledger.db.execute('SELECT model_config,budget_window FROM request_pricing WHERE request_id=?',
        (request['id'],)).fetchone()
    expected=expected_config(cap['input_tokens'])
    if (not saved or saved[1]!=unit or json.loads(saved[0])!=expected
            or request['role'] not in {'ada','planning_owner'}
            or any(request[key]!=cap[name] for key,name in
                (('reserve_input','input_tokens'),('reserve_output','output_tokens'),('reserve_cost','cost_micros')))):
        raise ValueError('priority_request_pricing_missing_or_changed')
    return expected


def records(ledger):
    """Map authoritative ledger rows to the pure policy without changing them."""
    result=[]
    for run_id,body in ledger.db.execute('SELECT id,manifest FROM runs ORDER BY rowid').fetchall():
        manifest=json.loads(body)
        if manifest.get('budget_window') not in policy.UNITS:continue
        unit=_unit(ledger,manifest,run_id);claim=_claim(ledger,run_id);rows=[]
        ids=[r[0] for r in ledger.db.execute('SELECT id FROM requests WHERE run_id=? ORDER BY rowid',(run_id,))]
        for rid in ids:
            r=ledger.request(rid);correction=rid.endswith(':contract:1')
            if ':contract:' in rid and not correction:raise ValueError('priority_correction_identity_invalid')
            _frozen_pricing(ledger,unit,r,rows)
            role='owner' if r['role']=='planning_owner' else r['role']
            row={'id':rid,'role':role,'kind':'correction' if correction else 'ordinary',
                'reservation':{'input_tokens':r['reserve_input'],'output_tokens':r['reserve_output'],'cost_micros':r['reserve_cost']},
                'status':r['status'],'actual_input':r['actual_input'],'actual_output':r['actual_output'],
                'actual_cost':r['actual_cost'],'error':r['error']}
            if claim and rid==claim['parent_request_id']:
                row.update(error='host_contract_rejected',repair_eligible=True)
            elif policy.bound_recovery(ledger.plan.get('priority_policy')) and rid==policy.BOUND_PARENT:
                # A settled transport is still the exact preserved host failure.
                # Only the coordinator's bound, validated child may clear it.
                row.update(error='host_contract_rejected',repair_eligible=True)
            if correction:
                if not claim or rid!=claim['repair_request_id'] or r['projection']!=claim['repair_payload_sha256']:
                    raise ValueError('priority_correction_registry_required')
                row.update(target_request_id=claim['parent_request_id'],correction_receipt_sha256=digest(claim))
                if r['status']=='SETTLED' and not _validated_correction(ledger,run_id,claim,r):
                    row['error']='host_correction_not_validated'
            rows.append(row)
        if (policy.audit_successor(ledger.plan.get('priority_policy'))
                and run_id==policy.AUDIT_SUCCESSOR['retired_qualification_run_id']):
            if unit!=policy.QUALIFICATION or len(rows)!=4:
                raise ValueError('priority_retired_qualification_changed')
            rows[-1].update(error='host_contract_rejected',repair_eligible=False)
            unit=policy.RETIRED_QUALIFICATION
        elif (policy.mapping_successor(ledger.plan.get('priority_policy'))
                and run_id==policy.MAPPING_SUCCESSOR['retired_qualification_run_id']):
            if unit!=policy.QUALIFICATION or len(rows)!=2:
                raise ValueError('priority_mapping_retired_qualification_changed')
            rows[-1].update(error='host_contract_rejected',repair_eligible=False)
            unit=policy.MAPPING_RETIRED_QUALIFICATION
        elif (policy.reference_successor(ledger.plan.get('priority_policy'))
                and run_id==policy.REFERENCE_SUCCESSOR['retired_qualification_run_id']):
            if unit!=policy.QUALIFICATION or len(rows)!=4:
                raise ValueError('priority_reference_retired_qualification_changed')
            rows[-1].update(error='host_contract_rejected',repair_eligible=False)
            unit=policy.REFERENCE_RETIRED_QUALIFICATION
        elif (policy.staging_successor(ledger.plan.get('priority_policy'))
                and run_id==policy.STAGING_SUCCESSOR['retired_qualification_run_id']):
            if unit!=policy.QUALIFICATION or len(rows)!=5:
                raise ValueError('priority_staging_retired_qualification_changed')
            rows[-1].update(error='host_contract_rejected',repair_eligible=False)
            unit=policy.STAGING_RETIRED_QUALIFICATION
        elif (policy.representation_successor(ledger.plan.get('priority_policy'))
                and run_id==policy.REPRESENTATION_SUCCESSOR['retired_qualification_run_id']):
            if unit!=policy.QUALIFICATION or len(rows)!=6:
                raise ValueError('priority_representation_retired_qualification_changed')
            # Transport/contract completed; semantic NOT_MET remains in the sealed journal.
            unit=policy.REPRESENTATION_RETIRED_QUALIFICATION
        elif (policy.selection_successor(ledger.plan.get('priority_policy'))
                and run_id == policy.SELECTION_SUCCESSOR['retired_qualification_run_id']):
            if unit != policy.QUALIFICATION or len(rows) != 1 or claim:
                raise ValueError('priority_selection_retired_qualification_changed')
            rows[0].update(error='host_contract_rejected', repair_eligible=False)
            unit = policy.SELECTION_RETIRED_QUALIFICATION
        elif (policy.source_edges_successor(ledger.plan.get('priority_policy'))
                and run_id == policy.SOURCE_EDGES_SUCCESSOR['retired_qualification_run_id']):
            if unit != policy.QUALIFICATION or len(rows) != 1 or claim:
                raise ValueError('priority_source_edges_retired_qualification_changed')
            rows[0].update(error='host_contract_rejected', repair_eligible=False)
            unit = policy.SOURCE_EDGES_RETIRED_QUALIFICATION
        elif (plan_link.WINDOW in ledger.plan
                and run_id == plan_link.FAILED_QUALIFICATION):
            if unit != policy.QUALIFICATION or len(rows) != 1 or claim:
                raise ValueError('plan_link_retired_qualification_changed')
            rows[0].update(error='host_contract_rejected', repair_eligible=False)
            unit = plan_link.RETIRED
        elif incremental.WINDOW in ledger.plan and run_id == incremental.FAILED_QUALIFICATION:
            if unit != policy.QUALIFICATION or len(rows) != 3 or claim:
                raise ValueError('incremental_retired_qualification_changed')
            rows[-1].update(error='host_contract_rejected', repair_eligible=False)
            unit = incremental.RETIRED
        result.append({'unit':unit,'run_id':run_id,'requests':rows})
    return result


def current_totals(ledger):
    plan_sha,fingerprint=verify_history(ledger)
    usage=ledger.usage()
    return {'runs':ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0],
        'requests':usage[0],'input_tokens':usage[1],'output_tokens':usage[2],'occupied_micros':usage[3],
        'historical_plan_sha256':plan_sha,
        'historical_ledger_fingerprint':fingerprint}


def _checked(ledger):
    ledger._check_plan();plan=ledger.plan.get('priority_policy');policy._plan(plan)
    if 'bound_reference_recovery' in ledger.plan:
        from ada.state.bound_reference_bridge import verify_bridge
        verify_bridge(ledger,ledger.plan['bound_reference_recovery']['bridge'])
    if 'audit_text_successor' in ledger.plan:
        from ada.state.audit_text_successor_bridge import verify_bridge
        verify_bridge(ledger,ledger.plan['audit_text_successor']['bridge'])
    if 'mapping_successor' in ledger.plan:
        from ada.state.mapping_successor_bridge import verify_bridge
        verify_bridge(ledger,ledger.plan['mapping_successor']['bridge'])
    if 'reference_successor' in ledger.plan:
        from ada.state.reference_successor_bridge import verify_bridge
        verify_bridge(ledger,ledger.plan['reference_successor']['bridge'])
    if 'staging_successor' in ledger.plan:
        from ada.state.staging_successor_bridge import verify_bridge
        verify_bridge(ledger,ledger.plan['staging_successor']['bridge'])
    if 'representation_successor' in ledger.plan:
        from ada.state.representation_successor_bridge import verify_bridge
        verify_bridge(ledger,ledger.plan['representation_successor']['bridge'])
    if 'selection_successor' in ledger.plan:
        from ada.state.selection_successor_bridge import verify_bridge
        verify_bridge(ledger, ledger.plan['selection_successor']['bridge'])
    if 'source_edges_successor' in ledger.plan:
        from ada.state.source_edges_successor_bridge import verify_bridge
        verify_bridge(ledger, ledger.plan['source_edges_successor']['bridge'])
    if plan_link.WINDOW in ledger.plan:
        plan_link.verify_bridge(ledger, ledger.plan[plan_link.WINDOW]['bridge'])
    if incremental.WINDOW in ledger.plan:
        incremental.verify_bridge(ledger, ledger.plan[incremental.WINDOW]['bridge'])
    values=records(ledger);state=policy.validate_sequence(plan,values,unknowns=unknowns(ledger))
    policy.validate_ledger_totals(plan,values,current_totals(ledger))
    return plan,values,state


def _admissions(ledger):
    from ada.state import priority_admission
    names={r[0] for r in ledger.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'priority_admissions' not in names:return {}
    result={}
    for kind,body in ledger.db.execute('SELECT kind,body FROM priority_admissions').fetchall():
        record=json.loads(body)
        if record!=priority_admission.evidence(ledger,kind):
            raise ValueError('priority_admission_evidence_changed')
        result[kind]=priority_admission.summary(record)
    return result


def record_admission(ledger,kind,receipt=None):
    """Derive admission only from host-bound original evidence, never a digest."""
    from ada.state import priority_admission
    if receipt is not None:raise ValueError('priority_admission_summary_not_evidence')
    with ledger.sender_guard(),ledger.transaction():
        _,_,state=_checked(ledger)
        record=priority_admission.evidence(ledger,kind)
        proposed=_admissions(ledger);proposed[kind]=priority_admission.summary(record)
        policy._prerequisites(policy.QUALIFICATION if kind=='interfaces' else policy.FULL,state,proposed,
                              ledger.plan.get('priority_policy'))
        body=json.dumps(record,sort_keys=True)
        old=ledger.db.execute('SELECT body FROM priority_admissions WHERE kind=?',(kind,)).fetchone()
        if old and old[0]!=body:raise ValueError('priority_admission_immutable')
        ledger.db.execute('INSERT OR IGNORE INTO priority_admissions VALUES(?,?)',(kind,body))


def _slot(ledger,run_id,request_id,role=None):
    unit=_unit(ledger,_manifest(ledger,run_id),run_id)
    match=re.fullmatch(re.escape(run_id)+r':(ada|owner):(0|[1-9][0-9]*)(:contract:1)?',request_id or '')
    if not match:raise ValueError('priority_request_identity_invalid')
    logical_role=match[1];correction=bool(match[3]);index=int(match[2])
    if role is not None and role!=('planning_owner' if logical_role=='owner' else 'ada'):
        raise ValueError('priority_request_role_changed')
    existing=ledger.request(request_id)
    run_rows=[r for r in records(ledger) if r['run_id']==run_id][0]['requests']
    if not existing and not correction and any(item.get('error')=='host_correction_not_validated' for item in run_rows):
        raise ValueError('priority_correction_not_validated')
    ordinary=[r for r in run_rows if r['kind']=='ordinary']
    owner_count=sum(r['role']=='owner' for r in run_rows)
    if existing:
        prefix=run_rows[:next(i for i,item in enumerate(run_rows) if item['id']==request_id)]
        expected=_frozen_pricing(ledger,unit,existing,prefix)
        if existing['role']!=('planning_owner' if logical_role=='owner' else 'ada'):
            raise ValueError('priority_request_role_changed')
        return unit,expected,logical_role,correction
    if run_id in retired_run_ids(ledger):
        raise ValueError('priority_audit_successor_historical_run_sealed')
    if policy.audit_successor(ledger.plan.get('priority_policy')):
        store=getattr(ledger,'_priority_run_stores',{}).get(run_id)
        saved=store.load() if store is not None else None
        if saved and saved.get('done') is True:
            raise ValueError('priority_audit_successor_terminal_run_sealed')
    if correction:
        parent=ledger.request(request_id[:-11]);claim=_claim(ledger,run_id)
        if (not parent or not claim or claim['repair_request_id']!=request_id
                or parent['role']!=('planning_owner' if logical_role=='owner' else 'ada')):
            raise ValueError('priority_correction_registry_required')
        if unit==policy.COMPATIBILITY[3] and request_id!=policy.BOUND_PARENT+':contract:1':
            raise ValueError('priority_bound_correction_parent_changed')
    elif index!=sum(r['role']==logical_role for r in ordinary):
        raise ValueError('priority_request_out_of_order')
    caps=policy.request_caps(unit,len(ordinary),kind='correction' if correction else 'ordinary',
        role=logical_role,owner_requests=owner_count,plan=ledger.plan.get('priority_policy'))
    return unit,expected_config(caps['input_tokens']),logical_role,correction


def request_config(ledger,run_id,request_id):
    return _slot(ledger,run_id,request_id)[1]


def register(ledger,manifest,*,run_id=None,store=None):
    _authorized(ledger)
    unit=_unit(ledger,manifest);plan,values,state=_checked(ledger)
    if unit in state['units']:raise ValueError('priority_run_restart_forbidden')
    recovery=ledger.plan.get('bound_reference_recovery')
    if plan_link.WINDOW in ledger.plan:
        if manifest['priority_workflow_freeze'] != ledger.plan[incremental.latest(ledger.plan).WINDOW]['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'source_edges_successor' in ledger.plan:
        if manifest['priority_workflow_freeze'] != ledger.plan['source_edges_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'selection_successor' in ledger.plan:
        if manifest['priority_workflow_freeze'] != ledger.plan['selection_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'representation_successor' in ledger.plan:
        if manifest['priority_workflow_freeze']!=ledger.plan['representation_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'staging_successor' in ledger.plan:
        if manifest['priority_workflow_freeze']!=ledger.plan['staging_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'reference_successor' in ledger.plan:
        if manifest['priority_workflow_freeze']!=ledger.plan['reference_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'mapping_successor' in ledger.plan:
        if manifest['priority_workflow_freeze']!=ledger.plan['mapping_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif 'audit_text_successor' in ledger.plan:
        if manifest['priority_workflow_freeze']!=ledger.plan['audit_text_successor']['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif recovery:
        if manifest['priority_workflow_freeze']!=recovery['bridge']['current_workflow_freeze']:
            raise ValueError('priority_workflow_freeze_changed')
    elif values and any(_manifest(ledger,r['run_id'])['priority_workflow_freeze']!=manifest['priority_workflow_freeze'] for r in values):
        raise ValueError('priority_workflow_freeze_changed')
    policy._prerequisites(unit,state,_admissions(ledger),plan)
    future=policy.future_reservation(plan,values)
    policy.check_affordability(state['accounted_micros'],0,future['protected_micros'],plan)
    if 'selection_successor' in ledger.plan:
        require_selection_execution(ledger)
        from ada.cli_gate_a_priority import manifest_for, materials
        window = 'source_edges_successor' if 'source_edges_successor' in ledger.plan else 'selection_successor'
        if plan_link.WINDOW in ledger.plan:
            window = incremental.latest(ledger.plan).WINDOW
        freeze = getattr(ledger, '_' + window + '_freeze')
        expected = manifest_for(ledger, freeze, unit, *materials(freeze, unit))
        if json.dumps(manifest,sort_keys=True) != json.dumps(expected,sort_keys=True):
            raise ValueError('selection_successor_registration_manifest_changed')
        require_selection_credential(manifest['model_config']['credential_ref'])
        if run_id is not None:
            from ada.state.readiness_store import ReadinessStore, ReadOnlyReadinessStore
            roots = {ctx['store'].directory.parent.resolve()
                     for ctx in getattr(ledger, '_' + window + '_contexts').values()}
            if (not isinstance(store,ReadinessStore) or not re.fullmatch('[0-9a-f]{32}',run_id)
                    or isinstance(store,ReadOnlyReadinessStore)
                    or store.run_id!=run_id
                    or store.directory.parent.resolve() not in roots
                    or store.directory.name!=run_id or store._lock.closed):
                raise ValueError('selection_successor_open_run_journal_required')
            database = next((row[2] for row in store.connection.execute('PRAGMA database_list')
                             if row[1]=='main'), '')
            if (not database or not Path(database).is_file()
                    or Path(database).resolve()!=(store.directory/'state.sqlite').resolve()):
                raise ValueError('selection_successor_open_run_journal_required')
            if store.load() is not None or store.events():
                raise ValueError('selection_successor_new_run_journal_not_empty')
            # Exercise SQLite's journal creation, then roll back the probe row.
            if store.connection.in_transaction:
                raise ValueError('selection_successor_open_run_journal_required')
            try:
                store.connection.execute('BEGIN IMMEDIATE')
                store.connection.execute("INSERT INTO checkpoint VALUES (1, 'null')")
            except sqlite3.OperationalError:
                raise ValueError('selection_successor_writable_run_journal_required') from None
            finally:
                store.connection.rollback()


def preview_pricing(ledger,run_id,manifest,request_id,role,reservation):
    """Read-only financial check; even success is not authorization to send."""
    plan,values,state=_checked(ledger)
    if manifest!=_manifest(ledger,run_id):raise ValueError('priority_run_manifest_changed')
    unit,config,logical_role,correction=_slot(ledger,run_id,request_id,role)
    caps=policy.amount(config['max_input_tokens'])
    if reservation!=Reservation(**caps):raise ValueError('priority_request_reservation_mismatch')
    claim=_claim(ledger,run_id) if correction else None
    decision=policy.assess_admission(plan,values,unit=unit,run_id=run_id,request_id=request_id,
        role=logical_role,kind='correction' if correction else 'ordinary',
        target_request_id=claim['parent_request_id'] if claim else None,
        correction_receipt_sha256=digest(claim) if claim else None,
        unknowns=unknowns(ledger),admissions=_admissions(ledger),current_totals=current_totals(ledger))
    return (request_id,json.dumps(config,sort_keys=True),unit),decision


def pricing(ledger,run_id,manifest,request_id,role,reservation):
    _authorized(ledger)
    row,_=preview_pricing(ledger,run_id,manifest,request_id,role,reservation)
    if 'selection_successor' in ledger.plan:
        require_selection_execution(ledger)
        require_selection_credential(json.loads(row[1])['credential_ref'])
    return row


def require_selection_credential(credential_ref):
    credential = os.environ.get(credential_ref[4:], '')
    if not credential or not all('!' <= char <= '~' for char in credential):
        raise PermissionError('selection_successor_credential_unavailable_or_invalid')


def check_projection(ledger,run_id,request_id,projection):
    if request_id.endswith(':contract:1'):
        claim=_claim(ledger,run_id)
        if not claim or projection!=claim['repair_payload_sha256']:
            raise ValueError('priority_correction_payload_changed')
