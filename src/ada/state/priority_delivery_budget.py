"""Pure, deliberately disabled v30 delivery-window admission policy.

No database, credentials, network or mutation API. Host callers must obtain the
snapshot and records under the original ledger's transaction/sender guard. This
module validates proposed accounting; it does not confer execution authority.
"""
import copy
import hashlib
import json
import re
from ada.state.reference_successor_budget import (
    REFERENCE_SUCCESSOR,REFERENCE_CORRECTION_CAP,REFERENCE_RETIRED_QUALIFICATION,
)

from ada.state.staging_successor_budget import (
    STAGING_SUCCESSOR, STAGING_RETIRED_QUALIFICATION, STAGING_SCHEDULES,
)
from ada.state.representation_successor_budget import (
    REPRESENTATION_SUCCESSOR, REPRESENTATION_RETIRED_QUALIFICATION,
)

from ada.state.selection_successor_budget import SELECTION_SUCCESSOR, SELECTION_RETIRED_QUALIFICATION
from ada.state import plan_link_window as plan_link
from ada.state import incremental_window as incremental
from ada.state.source_edges_successor_budget import SOURCE_EDGES_SUCCESSOR, SOURCE_EDGES_RETIRED_QUALIFICATION

VERSION = 'gate-a-stage-plan-v30-priority-delivery'
PRIOR_PLAN_SHA256 = '76a7db01b832e308bab32fb61ec4403d575eaf0621ca44fe4812d5a473b34bda'
PRIOR_LEDGER_FINGERPRINT = '230fa21584a957c6dd16187283b8504c356a2a97fba202820c166bb8ceed17f9'
BASELINE = {'runs':48, 'requests':393, 'occupied_micros':22119246,
            'input_tokens':2161743, 'output_tokens':1175967}
BUDGET = 40000000
MODEL = 'qwen3.7-plus-2026-05-26'
OUTPUT = 12298
CORRECTION_CAP = 190000
BOUND_CORRECTION_CAP = 21000
BOUND_PARENT = '6eaffff9b21d425383657d065fa81797:ada:0'
BOUND_RECOVERY = {
    'version':'priority-bound-reference-recovery-v1',
    'prior_plan_sha256':'b7c5c3dc24662882d09c05a934e4328010d5d800df4aac1b82c253636ead67c7',
    'prior_ledger_fingerprint':'189136e822d907866ef48b11ef2ce1208573bcc371db95f2615d7f1b677b3f73',
    'parent_request_id':BOUND_PARENT,
    'child_request_id':BOUND_PARENT+':contract:1',
    'parent_response_sha256':'d9c5bbfab72b96e661879ecbf18aaa879ad00c6cb95157801dd15e9e3483316b',
    'max_stage_requests':445,'max_new_requests':48,'max_new_runs':5,
    'correction_input_cap':BOUND_CORRECTION_CAP,
}
AUDIT_SUCCESSOR = {
    'version':'priority-audit-text-successor-v1',
    'prior_plan_sha256':'d84bd978678743d635f1500365527aedee3adec57a7e0658000c59c097c61925',
    'prior_ledger_fingerprint':'647c6bb9b47d84413170ece4a1db3662e407a47cea835c56108b82137ab78fa6',
    'retired_qualification_run_id':'f4b3ba5dbd23460ba811bef178333cb5',
    'audit_policy':'action-audit-v2',
    'max_stage_requests':449,'max_stage_runs':58,
    'max_new_requests':44,'max_new_runs':2,
    'retired_ordinary_slots':1,'retired_correction_slots':1,
}
MAPPING_SUCCESSOR = {
    'version':'priority-mapping-successor-v1',
    'prior_plan_sha256':'26e472c7227fc863dee0990b7c4a2e5d66feeb27f4d9e4af4a09bcf7af4f7665',
    'prior_ledger_fingerprint':'1b915811c4db6ebdf8ca56f19ad88a4864f5a69bd110e1859b2d479711fa4bb4',
    'retired_qualification_run_id':'f950c3e0b5f1482283d6a8219b263dd6',
    'mapping_policy':'mapping-groups-v1','audit_policy':'action-audit-v2',
    'max_stage_requests':451,'max_stage_runs':59,
    'max_new_requests':44,'max_new_runs':2,
    'retired_ordinary_slots':3,'retired_correction_slots':1,
}
QUALIFICATION = 'priority-qualification'
RETIRED_QUALIFICATION = 'priority-retired-qualification'
MAPPING_RETIRED_QUALIFICATION = 'priority-mapping-retired-qualification'
FULL = 'priority-full-eight'
COMPATIBILITY = tuple('priority-interface-'+x for x in
    ('plan','draft','critique','repair','correction','investigation','owner'))
UNITS = COMPATIBILITY + (QUALIFICATION,FULL)
SCHEDULES = {**{u:(20000,) for u in COMPATIBILITY},
    QUALIFICATION:(20000,100000,120000,100000,160000),
    FULL:(20000,)+(120000,)*8+(100000,160000)+(160000,)*26}
# Whitelist hashes bind the two old unknown rows, not just their combined cost.
OLD_UNKNOWNS = (
    {'id':'1d777451f3774261a53707a6ef0511d8:ada:0','status':'UNKNOWN',
     'reserve_cost':114768,'actual_cost':None,'error':'timeout_unknown'},
    {'id':'3301180a21464a029e8046ff6256359d:ada:9','status':'UNKNOWN',
     'reserve_cost':188496,'actual_cost':None,'error':'http_failure'},
)


def sha(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _hash(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value) is not None


def _integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError('priority_invalid_'+name)
    return value


UNKNOWN_HASHES = frozenset(sha(row) for row in OLD_UNKNOWNS)


def check_unknowns(rows):
    if not isinstance(rows,list) or len(rows)!=2 or {sha(r) for r in rows} != UNKNOWN_HASHES:
        raise ValueError('priority_new_or_changed_unknown')


def amount(cap):
    if type(cap) is not int or cap not in {20000,BOUND_CORRECTION_CAP,100000,120000,160000,incremental.CORRECTION_CAP,CORRECTION_CAP,REFERENCE_CORRECTION_CAP}:
        raise ValueError('priority_input_cap_invalid')
    return {'input_tokens':cap,'output_tokens':OUTPUT,'cost_micros':cap*2+OUTPUT*8}


def proposal(prior_snapshot):
    """Build an inert proposal bound to one immutable historical ledger state."""
    if (not isinstance(prior_snapshot,dict)
            or any(prior_snapshot.get(k)!=v or type(prior_snapshot.get(k)) is not int for k,v in BASELINE.items())
            or prior_snapshot.get('plan_sha256')!=PRIOR_PLAN_SHA256
            or prior_snapshot.get('ledger_fingerprint')!=PRIOR_LEDGER_FINGERPRINT):
        raise ValueError('priority_historical_baseline_changed')
    check_unknowns(prior_snapshot.get('unknowns'))
    total=sum(amount(cap)['cost_micros'] for caps in SCHEDULES.values() for cap in caps)+2*amount(CORRECTION_CAP)['cost_micros']
    return {'version':VERSION,'baseline':copy.deepcopy(prior_snapshot),
        'model':MODEL,'input_price_micros_per_token':2,'output_price_micros_per_token':8,
        'max_output_tokens':12288,'output_reservation_tokens':OUTPUT,
        'max_input_bytes':262144,'thinking_budget':2048,'timeout_seconds':360,
        'temperature':0.6,'transport_retries':0,'seed':1729,
        'max_runs':57,'max_stage_requests':444,'max_stage_cost_micros':BUDGET,
        'max_tool_calls_per_run':40,'max_full_owner_requests':4,
        'ordinary_schedules':{u:list(caps) for u,caps in SCHEDULES.items()},
        'correction_windows':[QUALIFICATION,FULL],
        'new_request_cap':51,'new_input_reservation':6420000,'new_output_reservation':627198,
        'max_stage_input_tokens':BASELINE['input_tokens']+6420000,
        'max_stage_output_tokens':BASELINE['output_tokens']+627198,
        'new_cost_reservation_micros':total,'max_cumulative_cost_micros':BASELINE['occupied_micros']+total,
        'paid_authorization_receipt':None,'paid_enabled':False,
        'capacity_and_review_receipt':None,
        'closure_sufficiency':'UNVERIFIED_FINITE_ATTEMPT'}


def _plan(plan):
    if not isinstance(plan,dict):
        raise ValueError('priority_proposal_changed_or_unapproved')
    expected=proposal(plan.get('baseline'))
    if 'bound_reference_recovery' in plan:
        expected['bound_reference_recovery']=copy.deepcopy(BOUND_RECOVERY)
    if 'audit_text_successor' in plan:
        if 'bound_reference_recovery' not in plan:
            raise ValueError('priority_audit_successor_requires_bound_history')
        expected['audit_text_successor']=copy.deepcopy(AUDIT_SUCCESSOR)
    if 'mapping_successor' in plan:
        if 'audit_text_successor' not in plan:
            raise ValueError('priority_mapping_successor_requires_audit_history')
        expected['mapping_successor']=copy.deepcopy(MAPPING_SUCCESSOR)
    if 'reference_successor' in plan:
        if 'mapping_successor' not in plan:
            raise ValueError('priority_reference_successor_requires_mapping_history')
        expected['reference_successor']=copy.deepcopy(REFERENCE_SUCCESSOR)
    if 'staging_successor' in plan:
        if 'reference_successor' not in plan:
            raise ValueError('priority_staging_requires_reference_history')
        expected['staging_successor']=copy.deepcopy(STAGING_SUCCESSOR)
        for key in ('max_stage_input_tokens','max_stage_output_tokens'):
            expected[key]=STAGING_SUCCESSOR[key]
    if 'representation_successor' in plan:
        if 'staging_successor' not in plan:
            raise ValueError('priority_representation_requires_staging_history')
        expected['representation_successor']=copy.deepcopy(REPRESENTATION_SUCCESSOR)
        for key in ('max_stage_input_tokens','max_stage_output_tokens'):
            expected[key]=REPRESENTATION_SUCCESSOR[key]
    if 'selection_successor' in plan:
        if 'representation_successor' not in plan:
            raise ValueError('priority_selection_requires_representation_history')
        expected['selection_successor'] = copy.deepcopy(SELECTION_SUCCESSOR)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            expected[key] = SELECTION_SUCCESSOR[key]
    if 'source_edges_successor' in plan:
        if 'selection_successor' not in plan:
            raise ValueError('priority_source_edges_requires_selection_history')
        expected['source_edges_successor'] = copy.deepcopy(SOURCE_EDGES_SUCCESSOR)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            expected[key] = SOURCE_EDGES_SUCCESSOR[key]
    if plan_link.WINDOW in plan:
        if not source_edges_successor(plan):
            raise ValueError('plan_link_predecessor_required')
        expected[plan_link.WINDOW] = plan_link.POLICY
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            expected[key] = plan_link.POLICY[key]
    if incremental.WINDOW in plan:
        if plan.get(plan_link.WINDOW) != plan_link.POLICY:
            raise ValueError('incremental_predecessor_required')
        expected[incremental.WINDOW] = incremental.POLICY
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            expected[key] = incremental.POLICY[key]
    if plan!=expected:
        raise ValueError('priority_proposal_changed_or_unapproved')


def bound_recovery(plan):
    """An exact subpolicy, never a general neutral-interface correction switch."""
    return isinstance(plan,dict) and plan.get('bound_reference_recovery')==BOUND_RECOVERY


def audit_successor(plan):
    return isinstance(plan,dict) and plan.get('audit_text_successor')==AUDIT_SUCCESSOR


def mapping_successor(plan):
    return isinstance(plan,dict) and plan.get('mapping_successor')==MAPPING_SUCCESSOR


def reference_successor(plan):
    return isinstance(plan,dict) and plan.get('reference_successor')==REFERENCE_SUCCESSOR


def staging_successor(plan):
    return isinstance(plan,dict) and plan.get('staging_successor')==STAGING_SUCCESSOR


def representation_successor(plan):
    return isinstance(plan,dict) and plan.get('representation_successor')==REPRESENTATION_SUCCESSOR


def selection_successor(plan):
    return isinstance(plan, dict) and plan.get('selection_successor') == SELECTION_SUCCESSOR


def source_edges_successor(plan):
    return isinstance(plan, dict) and plan.get('source_edges_successor') == SOURCE_EDGES_SUCCESSOR


def correction_cap(plan):
    return REFERENCE_CORRECTION_CAP if reference_successor(plan) else CORRECTION_CAP


def _schedule(unit, plan):
    if unit == incremental.RETIRED and plan.get(incremental.WINDOW) == incremental.POLICY:
        return STAGING_SCHEDULES[QUALIFICATION][:3]
    if unit == plan_link.RETIRED and plan.get(plan_link.WINDOW) == plan_link.POLICY:
        return STAGING_SCHEDULES[QUALIFICATION][:1]
    if unit == SOURCE_EDGES_RETIRED_QUALIFICATION and source_edges_successor(plan):
        return STAGING_SCHEDULES[QUALIFICATION][:1]
    if unit == SELECTION_RETIRED_QUALIFICATION and selection_successor(plan):
        return STAGING_SCHEDULES[QUALIFICATION][:1]
    if unit==REPRESENTATION_RETIRED_QUALIFICATION and representation_successor(plan):
        return STAGING_SCHEDULES[QUALIFICATION]
    if staging_successor(plan):
        if unit==STAGING_RETIRED_QUALIFICATION:return SCHEDULES[QUALIFICATION]
        if unit in STAGING_SCHEDULES:return STAGING_SCHEDULES[unit]
    if unit==REFERENCE_RETIRED_QUALIFICATION and reference_successor(plan):
        return SCHEDULES[QUALIFICATION][:4]
    if unit==MAPPING_RETIRED_QUALIFICATION and mapping_successor(plan):
        return SCHEDULES[QUALIFICATION][:2]
    if unit==RETIRED_QUALIFICATION and audit_successor(plan):
        return SCHEDULES[QUALIFICATION][:4]
    if unit not in SCHEDULES:
        raise ValueError('priority_unknown_unit')
    return SCHEDULES[unit]


def request_caps(unit, ordinary_index, *, kind='ordinary', role='ada', owner_requests=0, plan=None):
    """Caps describe a slot; they never create a run, request or authorization."""
    schedule=_schedule(unit,plan)
    _integer(ordinary_index,'ordinary_index');_integer(owner_requests,'owner_requests')
    if role not in {'ada','owner'}:
        raise ValueError('priority_role_invalid')
    if kind=='correction':
        # This window wires correction only for supported ADA requirement
        # tools. Owner contract failures stop; unused ADA capacity cannot grant
        # a new owner correction route or be converted into an ordinary retry.
        if role!='ada':
            raise ValueError('priority_owner_correction_unavailable')
        special=bound_recovery(plan) and unit==COMPATIBILITY[3] and ordinary_index==1
        if not special and (unit not in {QUALIFICATION,FULL} or not 1<=ordinary_index<=len(schedule)):
            raise ValueError('priority_correction_not_available')
        cap=BOUND_CORRECTION_CAP if special else correction_cap(plan)
        if unit == QUALIFICATION and plan and incremental.WINDOW in plan:
            cap = incremental.CORRECTION_CAP
    elif kind=='ordinary':
        if ordinary_index>=len(schedule):
            raise ValueError('priority_ordinary_slot_exhausted')
        cap=schedule[ordinary_index]
    else:
        raise ValueError('priority_request_kind_invalid')
    if unit in COMPATIBILITY:
        expected='owner' if unit==COMPATIBILITY[-1] else 'ada'
        if role!=expected:raise ValueError('priority_interface_role_mismatch')
    elif role=='owner':
        # Ordinary owner requests consume the same full-run shared request pool.
        if unit!=FULL or ordinary_index<(12 if staging_successor(plan) else 11) or owner_requests>=4:
            raise ValueError('priority_owner_slot_unavailable')
    return amount(cap)


def validate_sequence(plan, runs, *, unknowns=None):
    """Validate original-ledger new-window records, including failed attempts.

    A run has unit/run_id/requests. Each request has id, kind, role, reservation,
    status, actual_input/output/cost (settled only), and error (None on success).
    Corrections additionally bind target_request_id and host correction receipt.
    """
    _plan(plan)
    check_unknowns(plan['baseline']['unknowns'] if unknowns is None else unknowns)
    allowed=(UNITS+((RETIRED_QUALIFICATION,) if audit_successor(plan) else ())
             +((MAPPING_RETIRED_QUALIFICATION,) if mapping_successor(plan) else ())
             +((REFERENCE_RETIRED_QUALIFICATION,) if reference_successor(plan) else ())
             +((STAGING_RETIRED_QUALIFICATION,) if staging_successor(plan) else ())
             +((REPRESENTATION_RETIRED_QUALIFICATION,) if representation_successor(plan) else ())
             +((SELECTION_RETIRED_QUALIFICATION,) if selection_successor(plan) else ())
             +((SOURCE_EDGES_RETIRED_QUALIFICATION,) if source_edges_successor(plan) else ())
             +((plan_link.RETIRED,) if plan_link.WINDOW in plan else ())
             +((incremental.RETIRED,) if incremental.WINDOW in plan else ()))
    if not isinstance(runs,list) or len(runs)>len(allowed):
        raise ValueError('priority_runs_invalid')
    units=set(); run_ids=set(); request_ids=set(); summaries={}; occupied=0
    occupied_input=BASELINE['input_tokens']; occupied_output=BASELINE['output_tokens']
    for run in runs:
        if not isinstance(run,dict):raise ValueError('priority_run_record_invalid')
        unit=run.get('unit');run_id=run.get('run_id')
        if unit not in allowed or unit in units:
            raise ValueError('priority_duplicate_or_unknown_unit')
        if not isinstance(run_id,str) or not run_id or run_id in run_ids:
            raise ValueError('priority_duplicate_or_invalid_run_id')
        units.add(unit);run_ids.add(run_id)
        rows=run.get('requests')
        if not isinstance(rows,list):raise ValueError('priority_request_records_required')
        if unit==RETIRED_QUALIFICATION and (run_id!=AUDIT_SUCCESSOR['retired_qualification_run_id']
                or len(rows)!=4 or any(not isinstance(row,dict) or row.get('status')!='SETTLED' or row.get('kind')!='ordinary'
                    or row.get('role')!='ada' for row in rows)):
            raise ValueError('priority_retired_qualification_changed')
        if unit==MAPPING_RETIRED_QUALIFICATION and (run_id!=MAPPING_SUCCESSOR['retired_qualification_run_id']
                or len(rows)!=2 or any(not isinstance(row,dict) or row.get('status')!='SETTLED' or row.get('kind')!='ordinary'
                    or row.get('role')!='ada' for row in rows)):
            raise ValueError('priority_mapping_retired_qualification_changed')
        if unit==REFERENCE_RETIRED_QUALIFICATION and (run_id!=REFERENCE_SUCCESSOR['retired_qualification_run_id']
                or len(rows)!=4 or any(not isinstance(row,dict) or row.get('status')!='SETTLED' or row.get('kind')!='ordinary'
                    or row.get('role')!='ada' for row in rows)):
            raise ValueError('priority_reference_retired_qualification_changed')
        if unit==STAGING_RETIRED_QUALIFICATION and (run_id!=STAGING_SUCCESSOR['retired_qualification_run_id']
                or len(rows)!=5 or any(not isinstance(row,dict) or row.get('status')!='SETTLED' or row.get('kind')!='ordinary'
                    or row.get('role')!='ada' for row in rows)):
            raise ValueError('priority_staging_retired_qualification_changed')
        if unit==REPRESENTATION_RETIRED_QUALIFICATION and (run_id!=REPRESENTATION_SUCCESSOR['retired_qualification_run_id']
                or len(rows)!=6 or any(not isinstance(row,dict) or row.get('status')!='SETTLED' or row.get('kind')!='ordinary'
                    or row.get('role')!='ada' or row.get('error') for row in rows)):
            raise ValueError('priority_representation_retired_qualification_changed')
        if unit == SELECTION_RETIRED_QUALIFICATION and (
                run_id != SELECTION_SUCCESSOR['retired_qualification_run_id'] or len(rows) != 1
                or not isinstance(rows[0], dict) or rows[0].get('status') != 'SETTLED'
                or rows[0].get('kind') != 'ordinary' or rows[0].get('role') != 'ada'
                or rows[0].get('error') != 'host_contract_rejected'
                or rows[0].get('repair_eligible') is not False):
            raise ValueError('priority_selection_retired_qualification_changed')
        if unit == SOURCE_EDGES_RETIRED_QUALIFICATION and (
                run_id != SOURCE_EDGES_SUCCESSOR['retired_qualification_run_id'] or len(rows) != 1
                or not isinstance(rows[0], dict) or rows[0].get('status') != 'SETTLED'
                or rows[0].get('kind') != 'ordinary' or rows[0].get('role') != 'ada'
                or rows[0].get('error') != 'host_contract_rejected'
                or rows[0].get('repair_eligible') is not False):
            raise ValueError('priority_source_edges_retired_qualification_changed')
        if unit == incremental.RETIRED:
            if (run_id != incremental.FAILED_QUALIFICATION or len(rows) != 3
                    or any(row.get('status') != 'SETTLED' or row.get('kind') != 'ordinary'
                           or row.get('role') != 'ada' for row in rows)
                    or [row.get('error') for row in rows] != [None, None, 'host_contract_rejected']
                    or rows[-1].get('repair_eligible') is not False):
                raise ValueError('incremental_retired_qualification_changed')
        if unit == plan_link.RETIRED and (
                run_id != plan_link.FAILED_QUALIFICATION or len(rows) != 1
                or not isinstance(rows[0], dict) or rows[0].get('status') != 'SETTLED'
                or rows[0].get('kind') != 'ordinary' or rows[0].get('role') != 'ada'
                or rows[0].get('error') != 'host_contract_rejected'
                or rows[0].get('repair_eligible') is not False):
            raise ValueError('plan_link_retired_qualification_changed')
        normal=0; corrections=0; owners=0; accounted=0; by_id={}; pending=False
        failed=set()
        for row in rows:
            if not isinstance(row,dict):raise ValueError('priority_request_record_invalid')
            rid=row.get('id');kind=row.get('kind');role=row.get('role')
            if not isinstance(rid,str) or not rid.startswith(run_id+':') or rid in request_ids:
                raise ValueError('priority_request_identity_invalid')
            if pending:raise ValueError('priority_pending_request_blocks_send')
            caps=request_caps(unit,normal,kind=kind,role=role,owner_requests=owners,plan=plan)
            if row.get('reservation')!=caps:
                raise ValueError('priority_request_reservation_mismatch')
            if kind=='correction':
                target=by_id.get(row.get('target_request_id'))
                if (corrections or target is None or target['kind']!='ordinary'
                        or target['id'] not in failed or target['role']!=role
                        or target.get('repair_eligible') is not True
                        or not _hash(row.get('correction_receipt_sha256'))):
                    raise ValueError('priority_correction_not_bound_or_exhausted')
                if unit==COMPATIBILITY[3] and (target['id']!=BOUND_PARENT
                        or rid!=BOUND_PARENT+':contract:1'):
                    raise ValueError('priority_bound_correction_parent_changed')
                corrections+=1
            else:
                if failed:raise ValueError('priority_failed_request_blocks_progress')
                normal+=1
            owners+=int(role=='owner')
            status=row.get('status')
            if status=='UNKNOWN':raise ValueError('priority_new_or_changed_unknown')
            if status=='PENDING':
                if any(row.get(k) is not None for k in ('actual_input','actual_output','actual_cost')):
                    raise ValueError('priority_pending_has_actual_usage')
                cost=caps['cost_micros'];pending=True
                inp=caps['input_tokens'];out=caps['output_tokens']
            elif status=='SETTLED':
                inp=_integer(row.get('actual_input'),'actual_input')
                out=_integer(row.get('actual_output'),'actual_output')
                cost=_integer(row.get('actual_cost'),'actual_cost')
                if inp>caps['input_tokens'] or out>caps['output_tokens'] or cost!=inp*2+out*8:
                    raise ValueError('priority_settlement_invalid')
                if row.get('error'):
                    failed.add(rid)
                elif kind=='correction':
                    failed.remove(row['target_request_id'])
            else:raise ValueError('priority_request_status_invalid')
            accounted+=cost;occupied_input+=inp;occupied_output+=out
            request_ids.add(rid);by_id[rid]=row
        if len(rows)>len(_schedule(unit,plan))+int(unit in {QUALIFICATION,FULL}
                or bound_recovery(plan) and unit==COMPATIBILITY[3]):
            raise ValueError('priority_run_request_limit')
        summaries[unit]={'ordinary':normal,'corrections':corrections,'owner_requests':owners,
                         'accounted_micros':accounted,'pending':pending,'failed':sorted(failed)}
        occupied+=accounted
    return {'units':summaries,'new_requests':len(request_ids),'new_runs':len(runs),
            'accounted_micros':BASELINE['occupied_micros']+occupied,
            'input_tokens':occupied_input,'output_tokens':occupied_output}


def future_reservation(plan, runs):
    """Protect every unconsumed route slot, separately from accounted expense.

    Already reserved pending slots and settled slots are excluded. Unused future
    correction slots remain protected; settlement savings do not create slots.
    """
    state=validate_sequence(plan,runs);cost=0;calls=0;inputs=0
    units = (QUALIFICATION,) if incremental.WINDOW in plan else UNITS
    for unit in units:
        used=state['units'].get(unit,{'ordinary':0,'corrections':0})
        caps=_schedule(unit,plan)[used['ordinary']:]
        cost+=sum(amount(c)['cost_micros'] for c in caps);calls+=len(caps);inputs+=sum(caps)
        if used['corrections']==0:
            cap=(BOUND_CORRECTION_CAP if bound_recovery(plan) and unit==COMPATIBILITY[3]
                 else correction_cap(plan) if unit in {QUALIFICATION,FULL} else None)
            if unit == QUALIFICATION and incremental.WINDOW in plan:
                cap = incremental.CORRECTION_CAP
            if cap is not None:cost+=amount(cap)['cost_micros'];calls+=1;inputs+=cap
    return {'protected_micros':cost,'protected_requests':calls,
            'protected_input_tokens':inputs,'protected_output_tokens':calls*OUTPUT}


def check_affordability(accounted_micros, request_reservation_micros, protected_micros, plan=None):
    for name,value in (('accounted',accounted_micros),('reservation',request_reservation_micros),
                       ('protected',protected_micros)):
        _integer(value,name)
    total=accounted_micros+request_reservation_micros+protected_micros
    ceiling=STAGING_SUCCESSOR['max_stage_cost_micros'] if staging_successor(plan) else BUDGET
    if plan and incremental.WINDOW in plan:
        ceiling = min(incremental.POLICY['max_stage_cost_micros'], ceiling - incremental.PROTECTED_FULL_MICROS)
    if total>ceiling:raise ValueError('priority_complete_future_route_unfunded')
    return total


def validate_ledger_totals(plan, runs, current_totals):
    """Compare all new-window records with totals read under the ledger lock.

    Unrelated requests, replaced ledgers or omitted rows cannot be hidden by
    sending a convenient subset of this window's request history.
    """
    state=validate_sequence(plan,runs)
    expected={'runs':BASELINE['runs']+state['new_runs'],
        'requests':BASELINE['requests']+state['new_requests'],
        'occupied_micros':state['accounted_micros'],
        'input_tokens':state['input_tokens'],'output_tokens':state['output_tokens'],
        'historical_plan_sha256':PRIOR_PLAN_SHA256,'historical_ledger_fingerprint':PRIOR_LEDGER_FINGERPRINT}
    if current_totals!=expected:raise ValueError('priority_live_ledger_totals_changed')
    return expected


def _prerequisites(unit, state, admissions, plan=None):
    if plan and incremental.WINDOW in plan:
        retired = state['units'].get(incremental.RETIRED)
        if not retired or retired['failed'] != [incremental.FAILED_QUALIFICATION + ':ada:2']:
            raise ValueError('incremental_predecessor_required')
    if plan and plan_link.WINDOW in plan:
        if unit != QUALIFICATION:
            raise ValueError('plan_link_qualification_only')
        retired = state['units'].get(plan_link.RETIRED)
        if not retired or retired['failed'] != [plan_link.FAILED_QUALIFICATION + ':ada:0']:
            raise ValueError('plan_link_predecessor_required')
    if source_edges_successor(plan):
        if unit not in {QUALIFICATION, FULL}:
            raise ValueError('priority_source_edges_historical_run_sealed')
        retired = state['units'].get(SOURCE_EDGES_RETIRED_QUALIFICATION)
        if not retired or retired['failed'] != [SOURCE_EDGES_SUCCESSOR['retired_qualification_run_id'] + ':ada:0']:
            raise ValueError('priority_source_edges_retired_qualification_required')
    if selection_successor(plan):
        if unit not in {QUALIFICATION, FULL}:
            raise ValueError('priority_selection_historical_run_sealed')
        retired = state['units'].get(SELECTION_RETIRED_QUALIFICATION)
        if not retired or retired['failed'] != [SELECTION_SUCCESSOR['retired_qualification_run_id'] + ':ada:0']:
            raise ValueError('priority_selection_retired_qualification_required')
    if representation_successor(plan):
        if unit not in {QUALIFICATION,FULL}:
            raise ValueError('priority_representation_historical_run_sealed')
        retired=state['units'].get(REPRESENTATION_RETIRED_QUALIFICATION)
        if (not retired or retired['ordinary']!=6 or retired['corrections'] or retired['pending'] or retired['failed']):
            raise ValueError('priority_representation_retired_qualification_required')
    if staging_successor(plan):
        if unit not in {QUALIFICATION,FULL}:
            raise ValueError('priority_staging_historical_run_sealed')
        retired=state['units'].get(STAGING_RETIRED_QUALIFICATION)
        if (not retired or retired['ordinary']!=5 or retired['corrections'] or retired['pending']
                or retired['failed']!=[STAGING_SUCCESSOR['retired_qualification_run_id']+':ada:4']):
            raise ValueError('priority_staging_retired_qualification_required')
    if reference_successor(plan):
        if unit not in {QUALIFICATION,FULL}:
            raise ValueError('priority_reference_successor_historical_run_sealed')
        retired=state['units'].get(REFERENCE_RETIRED_QUALIFICATION)
        if (not retired or retired['ordinary']!=4 or retired['corrections'] or retired['pending']
                or retired['failed']!=[REFERENCE_SUCCESSOR['retired_qualification_run_id']+':ada:3']):
            raise ValueError('priority_reference_retired_qualification_required')
    if mapping_successor(plan):
        if unit not in {QUALIFICATION,FULL}:
            raise ValueError('priority_mapping_successor_historical_run_sealed')
        retired=state['units'].get(MAPPING_RETIRED_QUALIFICATION)
        if (not retired or retired['ordinary']!=2 or retired['corrections'] or retired['pending']
                or retired['failed']!=[MAPPING_SUCCESSOR['retired_qualification_run_id']+':ada:1']):
            raise ValueError('priority_mapping_retired_qualification_required')
    if audit_successor(plan):
        if unit not in {QUALIFICATION,FULL}:
            raise ValueError('priority_audit_successor_historical_run_sealed')
        retired=state['units'].get(RETIRED_QUALIFICATION)
        if (not retired or retired['ordinary']!=4 or retired['corrections'] or retired['pending']
                or retired['failed']!=[AUDIT_SUCCESSOR['retired_qualification_run_id']+':ada:3']):
            raise ValueError('priority_retired_qualification_required')
    if bound_recovery(plan) and unit not in COMPATIBILITY[:4]:
        repaired=state['units'].get(COMPATIBILITY[3])
        if (not repaired or repaired['corrections']!=1 or repaired['failed'] or repaired['pending']):
            raise ValueError('priority_bound_correction_required')
    if unit in COMPATIBILITY:return
    for name in COMPATIBILITY:
        old=state['units'].get(name)
        if not old or old['ordinary']!=1 or old['failed'] or old['pending']:
            raise ValueError('priority_interfaces_incomplete')
    receipt=admissions.get('interfaces')
    if not _hash(receipt):raise ValueError('priority_interface_review_required')
    if unit==FULL:
        old=state['units'].get(QUALIFICATION)
        if not old or old['ordinary']!=len(_schedule(QUALIFICATION,plan)) or old['failed'] or old['pending']:
            raise ValueError('priority_qualification_incomplete')
        receipt=admissions.get('qualification')
        if (not isinstance(receipt,dict) or receipt.get('decision')!='PASS'
                or receipt.get('unresolved')!=0 or receipt.get('material_findings')!=0
                or not _hash(receipt.get('candidate_sha256'))
                or not isinstance(receipt.get('independent_reviews'),list)
                or len(set(receipt['independent_reviews']))!=2
                or any(not _hash(v) for v in receipt['independent_reviews'])):
            raise ValueError('priority_independent_qualification_required')


def assess_admission(plan, runs, *, unit, run_id, request_id, role='ada', kind='ordinary',
                     target_request_id=None, correction_receipt_sha256=None,
                     unknowns=None, admissions=None, current_totals=None):
    """Offline send decision. Financial eligibility is not paid permission."""
    state=validate_sequence(plan,runs,unknowns=unknowns)
    if current_totals is not None:validate_ledger_totals(plan,runs,current_totals)
    _prerequisites(unit,state,admissions or {},plan)
    if any(x['pending'] for x in state['units'].values()):
        raise ValueError('priority_pending_request_blocks_send')
    staged=copy.deepcopy(runs)
    matching=[r for r in staged if r['unit']==unit]
    if matching:
        run=matching[0]
        if run['run_id']!=run_id:raise ValueError('priority_run_restart_forbidden')
    else:
        if any(r['run_id']==run_id for r in staged):raise ValueError('priority_run_id_reused')
        run={'unit':unit,'run_id':run_id,'requests':[]};staged.append(run)
    old=state['units'].get(unit,{'ordinary':0,'owner_requests':0})
    caps=request_caps(unit,old['ordinary'],kind=kind,role=role,owner_requests=old['owner_requests'],plan=plan)
    row={'id':request_id,'kind':kind,'role':role,'reservation':caps,'status':'PENDING',
         'target_request_id':target_request_id,'correction_receipt_sha256':correction_receipt_sha256}
    run['requests'].append(row)
    after=validate_sequence(plan,staged,unknowns=unknowns)
    protected=future_reservation(plan,staged)
    total=check_affordability(state['accounted_micros'],caps['cost_micros'],protected['protected_micros'],plan)
    request_limit=(incremental.POLICY['max_stage_requests'] if incremental.WINDOW in plan
                   else plan_link.POLICY['max_stage_requests'] if plan_link.WINDOW in plan
                   else SOURCE_EDGES_SUCCESSOR['max_stage_requests'] if source_edges_successor(plan)
                   else SELECTION_SUCCESSOR['max_stage_requests'] if selection_successor(plan)
                   else REPRESENTATION_SUCCESSOR['max_stage_requests'] if representation_successor(plan)
                   else STAGING_SUCCESSOR['max_stage_requests'] if staging_successor(plan)
                   else REFERENCE_SUCCESSOR['max_stage_requests'] if reference_successor(plan)
                   else MAPPING_SUCCESSOR['max_stage_requests'] if mapping_successor(plan)
                   else AUDIT_SUCCESSOR['max_stage_requests'] if audit_successor(plan)
                   else BOUND_RECOVERY['max_stage_requests'] if bound_recovery(plan) else 444)
    run_limit=(incremental.POLICY['max_stage_runs'] if incremental.WINDOW in plan
                   else plan_link.POLICY['max_stage_runs'] if plan_link.WINDOW in plan
                   else SOURCE_EDGES_SUCCESSOR['max_stage_runs'] if source_edges_successor(plan)
                   else SELECTION_SUCCESSOR['max_stage_runs'] if selection_successor(plan)
                   else REPRESENTATION_SUCCESSOR['max_stage_runs'] if representation_successor(plan)
               else STAGING_SUCCESSOR['max_stage_runs'] if staging_successor(plan)
               else REFERENCE_SUCCESSOR['max_stage_runs'] if reference_successor(plan)
               else MAPPING_SUCCESSOR['max_stage_runs'] if mapping_successor(plan)
               else AUDIT_SUCCESSOR['max_stage_runs'] if audit_successor(plan) else 57)
    if (BASELINE['requests']+after['new_requests']+protected['protected_requests']>request_limit
            or BASELINE['runs']+after['new_runs']>run_limit
            or after['input_tokens']+protected['protected_input_tokens']>plan['max_stage_input_tokens']
            or after['output_tokens']+protected['protected_output_tokens']>plan['max_stage_output_tokens']):
        raise ValueError('priority_complete_future_route_unfunded')
    return {'can_send':False,'reason':'priority_paid_window_not_authorized',
            'accounted_micros':state['accounted_micros'],'request_reservation':caps,
            **protected,'projected_cumulative_micros':total,
            'paid_authorization_receipt':None,'paid_enabled':False,
            'live_ledger_totals_checked':current_totals is not None}


def require_send(*args, **kwargs):
    assess_admission(*args, **kwargs)
    raise PermissionError('priority_paid_window_not_authorized')
