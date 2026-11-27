"""Approved v29 relation comparison: fixed slots on the original stage ledger.

Host-only policy. Neither model output nor a manifest may grant retry/qualification.
Future reservations are affordability checks, never duplicate expense entries.
"""
import copy
import hashlib
import json
import re
from datetime import datetime, timezone

from ada.state.control import Reservation
from ada.state.delivery_comparison_budget import expected_config as prior_config
from ada.state.gate_a_budget import normalize
from ada.state.gate_a_pilot_budget import check_unknowns

VERSION = 'gate-a-stage-plan-v29-relation-reasoning'
AUTHORIZATION = {'url': 'https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6387264612',
    'body_sha256': '7753e123f775c96c3714e688fa0a1b56edbd95c9962b9d9b14cb9e11275d4e22'}
PRIOR_PLAN_SHA256 = 'da18389d3e85a7bce19f22acad8f6af1399b610f9ce0b971d366e9521aa8f053'
BASELINE = (383, 2136700, 1135900, 21748624)
CAPS = (20000, 100000, 120000, 100000, 160000)
CAL = 'relation-calibration'
RETRY = 'relation-calibration-retry'
RECOVERY = 'relation-schema-recovery'
V2_CAL = 'relation-v2-calibration'
V2_RECAL = 'relation-v2-comprehensive-calibration'
FULL = 'relation-full-eight'
FORMAL = tuple('relation-'+s for s in ('U1-O','U1-N','U2-N','U2-O','U1R-N','U1R-O'))
DIAGNOSTIC = tuple(f'relation-diagnostic-{i}' for i in range(1,5))
SCHEDULES = {CAL:CAPS, RETRY:CAPS, **{u:CAPS for u in FORMAL},
    **{u:(100000,) for u in DIAGNOSTIC}, FULL:(20000,)+(120000,)*8+(100000,160000)}
LEGACY_SCHEDULES = dict(SCHEDULES)
SCHEDULES[RECOVERY] = CAPS
SCHEDULES[V2_CAL] = CAPS
SCHEDULES[V2_RECAL] = CAPS
PROTECTED = FORMAL+DIAGNOSTIC
FORMAT_CAP = 190000
FUTURE_BUFFER = 11338592
# Admissions are host-only sealed receipts, never model tools or manifest flags.
# Kept outside source hashes so recording evaluation cannot change frozen prompts.


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def is_sha(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value) is not None


def amount(cap):
    return Reservation(cap,12298,cap*2+12298*8)


def cost(unit):
    return sum(amount(c).cost_micros for c in SCHEDULES[unit])


def expected_config(cap=CAPS[0],seed=1729):
    if cap not in set(CAPS)|{FORMAT_CAP}: raise ValueError('relation_capacity_not_authorized')
    return dict(prior_config(seed),version=VERSION,max_input_bytes=262144,max_input_tokens=cap)


def configuration(cap=CAPS[0],seed=1729):
    from ada.adapters.cloud import CloudConfig
    v=expected_config(cap,seed);v['provider_parameters']=tuple(tuple(x) for x in v['provider_parameters'])
    return CloudConfig(**v)


def arm(unit):
    return unit[-1] if unit in FORMAL else 'N'


def seed(unit):
    return 1730 if unit.startswith('relation-U1R-') else 1729


def upgrade_plan(previous):
    if sha(previous)!=PRIOR_PLAN_SHA256: raise ValueError('relation_prior_plan_changed')
    p=copy.deepcopy(previous)
    max_inputs=sum(sum(c) for c in LEGACY_SCHEDULES.values())+FORMAT_CAP
    p.update(version=VERSION,max_runs=56,max_proposals_per_run=11,max_tool_calls_per_run=11,
        format_repairs=1,max_input_bytes=262144,max_input_tokens=190000,
        reservation_policy='v29_per_position_protect_formal_and_diagnostics',
        max_reservation_per_call_micros=amount(FORMAT_CAP).cost_micros,
        all_call_reservations_micros=sum(cost(u) for u in LEGACY_SCHEDULES)+amount(FORMAT_CAP).cost_micros,
        budget_baseline=dict(zip(('calls','input_tokens','output_tokens','occupied_cost_micros'),BASELINE),runs=43),
        window_incremental_cost_caps={u:cost(u)+(amount(FORMAT_CAP).cost_micros if u==CAL else 0) for u in LEGACY_SCHEDULES},
        input_schedule={u:list(c) for u,c in LEGACY_SCHEDULES.items()},
        boundary='CNY40 cumulative. At most 13 new runs / 56 requests. Fixed position caps; '
        'one initial calibration format correction; one reviewed mechanism retry; no formal restart. '
        'Conditional 11-call full-scope validation requires independent qualification plus future buffer.')
    p['limits']={'stage':dict(calls=BASELINE[0]+56,input_tokens=BASELINE[1]+max_inputs,
        output_tokens=BASELINE[2]+56*12298,cost_micros=40000000),
        **{s:dict(calls=11,input_tokens=1240000,output_tokens=11*12298,cost_micros=3562224)
           for s in ('run','requirement')}}
    return p


def amend(ledger,new_plan,evidence):
    if new_plan.get('relation_v2_recalibration_authorization') is not None:
        from ada.state.relation_v2_recalibration import amend as recalibrate
        return recalibrate(ledger,new_plan,evidence)
    if new_plan.get('relation_v2_authorization') is not None:
        from ada.state.relation_v2_window import amend as amend_v2
        return amend_v2(ledger,new_plan,evidence)
    if new_plan.get("schema_recovery_authorization") is not None:
        from ada.state.relation_schema_recovery import amend as recover
        return recover(ledger,new_plan,evidence)
    if evidence!=AUTHORIZATION or new_plan!=upgrade_plan(ledger.plan):
        raise ValueError('invalid_relation_amendment')
    old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();check_unknowns(ledger)
        if ledger.usage()!=BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]!=43:
            raise ValueError('relation_historical_baseline_changed')
        if BASELINE[3]+cost(CAL)+amount(FORMAT_CAP).cost_micros+sum(cost(u) for u in PROTECTED)>40000000:
            raise ValueError('relation_base_window_unfunded')
        ledger.db.execute('CREATE TABLE IF NOT EXISTS relation_results '
            '(unit TEXT PRIMARY KEY,run_id TEXT UNIQUE NOT NULL,complete INTEGER NOT NULL,receipt_sha256 TEXT NOT NULL)')
        ledger.db.execute('CREATE TABLE IF NOT EXISTS relation_admissions '
            '(kind TEXT PRIMARY KEY,body TEXT NOT NULL)')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def run_model(ledger,manifest):
    unit=manifest.get('budget_window')
    if unit not in SCHEDULES: raise ValueError('relation_unit_required')
    from ada.state.relation_schema_recovery import AUTHORIZATION as recovery_authority
    enabled=ledger.plan.get('schema_recovery_authorization')==recovery_authority
    if (unit==RECOVERY and not enabled) or manifest.get('schema_recovery_authorization')!=(recovery_authority if enabled else None):
        raise ValueError('relation_schema_recovery_not_authorized')
    from ada.state.relation_v2_window import AUTHORIZATION as v2_authority, UNITS as v2_units
    v2=ledger.plan.get('relation_v2_authorization')==v2_authority
    if (ledger.plan.get('relation_v2_authorization') not in (None,v2_authority)
        or manifest.get('relation_v2_authorization')!=(v2_authority if v2 else None)
        or unit==V2_CAL and not v2 or v2 and unit not in (*v2_units,V2_RECAL)):
        raise ValueError('relation_v2_window_not_authorized')
    from ada.state.relation_v2_recalibration import AUTHORIZATION as recal_authority, UNITS as recal_units
    recal=ledger.plan.get('relation_v2_recalibration_authorization')==recal_authority
    if (ledger.plan.get('relation_v2_recalibration_authorization') not in (None,recal_authority)
        or manifest.get('relation_v2_recalibration_authorization')!=(recal_authority if recal else None)
        or unit==V2_RECAL and not recal or recal and unit not in recal_units):
        raise ValueError('relation_recal_window_not_authorized')
    p=copy.deepcopy(ledger.plan);p['max_proposals_per_run']=len(SCHEDULES[unit])
    scope=['S'+str(i) for i in range(1,9)] if unit==FULL else ['S1','S2']
    if (normalize(manifest.get('plan'))!=normalize(p)
        or normalize(manifest.get('model_config'))!=expected_config(SCHEDULES[unit][0],seed(unit))
        or manifest.get('relation_authorization')!=AUTHORIZATION
        or manifest.get('relation_arm')!=arm(unit)
        or manifest.get('reference_delivery',{}).get('arm')!='B'
        or manifest.get('reference_delivery',{}).get('version')!='reference-delivery-v1'
        or manifest.get('relation_reasoning')!=(('relation-reasoning-v2' if v2 else 'relation-reasoning-v1') if arm(unit)=='N' else None)
        or manifest.get('validation_scope')!={'deep_clause_ids':['S1','S2']}
        or manifest.get('relation_clause_ids')!=scope
        or not is_sha(manifest.get('relation_workflow_freeze'))
        or not is_sha(manifest.get('relation_experiment_freeze'))
        or any(manifest.get(k) is not True for k in ('requirement_analysis','requirement_traceability',
            'clause_drafting','clause_requirement_review')) or manifest.get('candidate_lineage')):
        raise ValueError('relation_run_config_not_authorized')
    if unit in DIAGNOSTIC:
        if not is_sha(manifest.get('diagnostic_input_sha256')):raise ValueError('relation_diagnostic_input_required')
    elif manifest.get('diagnostic_input_sha256') is not None:
        raise ValueError('relation_unexpected_diagnostic_seed')
    return expected_config(SCHEDULES[unit][0],seed(unit)),unit


def manifest_for(ledger,run_id):
    row=ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(run_id,)).fetchone()
    if not row:raise ValueError('run_unregistered')
    return json.loads(row[0])


def slot(run_id,unit,request_id):
    match=re.fullmatch(re.escape(run_id)+r':ada:(0|[1-9][0-9]*)(:format:1)?',request_id or '')
    if not match:raise ValueError('relation_request_identity_invalid')
    index=int(match[1]);correction=bool(match[2])
    if index>=len(SCHEDULES[unit]):raise ValueError('relation_slot_exhausted')
    if correction and unit!=CAL:raise ValueError('relation_format_not_allowed')
    return index,correction,FORMAT_CAP if correction else SCHEDULES[unit][index]


def request_config(ledger,run_id,request_id):
    _,unit=run_model(ledger,manifest_for(ledger,run_id))
    _,_,cap=slot(run_id,unit,request_id)
    return expected_config(cap,seed(unit))


def remaining_protected(ledger):
    done={r[0] for r in ledger.db.execute('SELECT unit FROM relation_results')}
    consumed={u:0 for u in PROTECTED}
    for u,n in ledger.db.execute('SELECT p.budget_window,count(*) FROM requests r JOIN request_pricing p '
            'ON r.id=p.request_id GROUP BY p.budget_window'):
        if u in consumed:consumed[u]=n
    return sum(sum(amount(c).cost_micros for c in SCHEDULES[u][consumed[u]:]) for u in PROTECTED if u not in done)


def register(ledger,manifest):
    _,unit=run_model(ledger,manifest);check_unknowns(ledger)
    previous=[json.loads(r[0]) for r in ledger.db.execute('SELECT manifest FROM runs')]
    if any(m.get('budget_window')==unit for m in previous):raise ValueError('relation_unit_already_registered')
    results={r[0]:r[1:] for r in ledger.db.execute('SELECT * FROM relation_results')}
    if unit==V2_RECAL:
        from ada.state.relation_v2_recalibration import check_registration
        check_registration(ledger,manifest,previous)
    if unit==V2_CAL:
        from ada.state.relation_v2_window import check_registration
        check_registration(ledger,manifest,previous)
    if unit==RECOVERY:
        from ada.state.relation_schema_recovery import check_registration
        check_registration(ledger,manifest,previous,results)
    if unit==RETRY:
        original=next((m for m in previous if m.get('budget_window')==CAL),None)
        repair=admission(ledger,'calibration_retry')
        if (not original or CAL not in results or results[CAL][1] or not isinstance(repair,dict)
            or any(m.get('budget_window') in PROTECTED for m in previous)
            or repair.get('failed_receipt_sha256')!=results[CAL][2]
            or repair.get('prior_freeze')!=original['relation_workflow_freeze']
            or repair.get('new_freeze')!=manifest['relation_workflow_freeze']
            or repair.get('new_freeze')==repair.get('prior_freeze')
            or repair.get('classification')!='verified_workflow_defect'
            or any(not is_sha(repair.get(k)) for k in ('diagnosis_sha256','offline_test_sha256','dedicated_review_sha256'))):
            raise ValueError('relation_retry_requires_reviewed_mechanism_fix')
        if ledger.usage()[3]+remaining_protected(ledger)+cost(RETRY)>40000000:
            raise ValueError('relation_retry_window_unfunded')
    v2=ledger.plan.get('relation_v2_authorization') is not None
    if unit in PROTECTED or v2 and unit==FULL:
        calibrations=(V2_RECAL,) if ledger.plan.get('relation_v2_recalibration_authorization') else ((V2_CAL,) if v2 else (CAL,RETRY,RECOVERY))
        good={results[u][0] for u in calibrations if u in results and results[u][1]}
        if not any(m.get('relation_run_id') in good and m.get('relation_workflow_freeze')==manifest['relation_workflow_freeze'] for m in previous):
            raise ValueError('relation_calibration_required')
    if unit in PROTECTED:
        if not set(PROTECTED[:PROTECTED.index(unit)])<=set(results):raise ValueError('relation_experiment_order')
        if any(m.get('budget_window') in PROTECTED and
            (m['relation_workflow_freeze'],m['relation_experiment_freeze'])!=
            (manifest['relation_workflow_freeze'],manifest['relation_experiment_freeze']) for m in previous):
            raise ValueError('relation_experiment_freeze_changed')
    if unit==FULL:
        q=admission(ledger,'full_scope_qualification')
        # Independent review receipt is read from host-only ledger state;
        # no model proposal or run manifest can grant this permission.
        if (not isinstance(q,dict) or q.get('qualified_arm')!='N'
            or q.get('experiment_freeze')!=manifest['relation_experiment_freeze']
            or q.get('workflow_freeze')!=manifest['relation_workflow_freeze']
            or q.get('unresolved')!=0 or q.get('material_errors')!=0
            or q.get('key_conditions_complete') is not True or q.get('diagnostics_passed')!=4
            or q.get('both_arms_all_passed') is not False
            or not set(PROTECTED)<=set(results)
            or not all(u in results and results[u][1] for u in FORMAL if arm(u)=='N')
            or not all(u in results and results[u][1] for u in DIAGNOSTIC)
            or q.get('result_hashes')!={u:results[u][2] for u in PROTECTED if u in results}
            or any(not is_sha(q.get(k)) for k in ('review_a_sha256','review_b_sha256','resolution_sha256'))):
            raise ValueError('relation_independent_qualification_required')
        if ledger.usage()[3]+cost(FULL)+FUTURE_BUFFER>40000000:raise ValueError('relation_full_scope_buffer_unfunded')


def pricing(ledger,run_id,manifest,request_id,role,reservation):
    _,unit=run_model(ledger,manifest);check_unknowns(ledger)
    index,correction,cap=slot(run_id,unit,request_id)
    if role!='ada' or reservation!=amount(cap):raise ValueError('relation_request_reservation_mismatch')
    if ledger.db.execute('SELECT 1 FROM relation_results WHERE run_id=?',(run_id,)).fetchone():
        raise ValueError('relation_terminal_run')
    rows=ledger.db.execute('SELECT id,error,status FROM requests WHERE run_id=?',(run_id,)).fetchall()
    ordinary=[r for r in rows if ':format:' not in r[0]]
    if correction:
        parent=ledger.request(request_id[:-9])
        if (not parent or parent['run_id']!=run_id or parent['status']!='SETTLED'
            or parent['error']!='invalid_proposal' or index!=len(ordinary)-1):
            raise ValueError('relation_format_parent_required')
        if any(':format:' in r[0] for r in rows):raise ValueError('relation_format_limit')
    else:
        if index!=len(ordinary):raise ValueError('relation_request_out_of_order')
        ids={r[0] for r in rows}
        if any(error and not (error=='invalid_proposal' and rid+':format:1' in ids)
            for rid,error,_ in rows):raise ValueError('relation_failed_request_no_retry')
    protected=remaining_protected(ledger)-(reservation.cost_micros if unit in PROTECTED else 0)
    # Also retain all remaining slots of a conditional retry/full run once entered.
    own=sum(amount(c).cost_micros for c in SCHEDULES[unit][index+1:]) if unit in {RETRY,RECOVERY,V2_CAL,V2_RECAL,FULL} else 0
    buffer=FUTURE_BUFFER if unit==FULL else 0
    if ledger.usage()[3]+reservation.cost_micros+protected+own+buffer>40000000:
        raise ValueError('relation_future_reserve_unfunded')
    return request_id,json.dumps(expected_config(cap,seed(unit)),sort_keys=True),unit


def record_terminal(ledger,run_id,complete,receipt_sha256):
    with ledger.transaction():
        ledger._check_plan();_,unit=run_model(ledger,manifest_for(ledger,run_id))
        if type(complete) is not bool or not is_sha(receipt_sha256):raise ValueError('relation_receipt_invalid')
        if complete:
            rows=ledger.db.execute('SELECT id,status,error FROM requests WHERE run_id=?',(run_id,)).fetchall()
            ids={r[0] for r in rows}
            if ({rid for rid in ids if ':format:' not in rid}!={f'{run_id}:ada:{i}' for i in range(len(SCHEDULES[unit]))}
                or any(status!='SETTLED' or (error and not (error=='invalid_proposal' and rid+':format:1' in ids))
                    for rid,status,error in rows)):
                raise ValueError('relation_completion_receipt_incomplete')
        value=(unit,run_id,int(complete),receipt_sha256)
        old=ledger.db.execute('SELECT * FROM relation_results WHERE unit=?',(unit,)).fetchone()
        if old and old!=value:raise ValueError('relation_receipt_changed')
        ledger.db.execute('INSERT OR IGNORE INTO relation_results VALUES(?,?,?,?)',value)


def admission(ledger,kind):
    row=ledger.db.execute('SELECT body FROM relation_admissions WHERE kind=?',(kind,)).fetchone()
    return json.loads(row[0]) if row else None


def record_admission(ledger,kind,receipt):
    """Operator/evaluator API only, unavailable to business tools and CLI flags.

    The caller must have completed the independent review and attach its hashes.
    This stores an auditable judgment, not an assertion that schema proves truth.
    Registration rechecks all results, hashes, ordering, freezes and funding.
    """
    required=({'failed_receipt_sha256','prior_freeze','new_freeze','classification',
        'diagnosis_sha256','offline_test_sha256','dedicated_review_sha256'} if kind=='calibration_retry' else
        {'qualified_arm','experiment_freeze','workflow_freeze','unresolved','material_errors',
        'key_conditions_complete','diagnostics_passed','both_arms_all_passed','result_hashes',
        'review_a_sha256','review_b_sha256','resolution_sha256'} if kind=='full_scope_qualification' else None)
    if required is None or not isinstance(receipt,dict) or set(receipt)!=required:
        raise ValueError('relation_admission_contract')
    hashes=[v for k,v in receipt.items() if k.endswith('_sha256') or k.endswith('_freeze')]
    if not all(is_sha(v) for v in hashes):raise ValueError('relation_admission_hash_required')
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();check_unknowns(ledger)
        if ledger.plan.get('version')!=VERSION:raise ValueError('relation_amendment_required')
        encoded=json.dumps(receipt,sort_keys=True);old=admission(ledger,kind)
        if old is not None and old!=receipt:raise ValueError('relation_admission_immutable')
        ledger.db.execute('INSERT OR IGNORE INTO relation_admissions VALUES(?,?)',(kind,encoded))
