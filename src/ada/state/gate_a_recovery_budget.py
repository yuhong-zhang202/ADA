"""One owner-approved recovery window on the original cumulative stage ledger."""
import copy
import hashlib
import json
from datetime import datetime,timezone
from ada.state.control import Reservation
from ada.state.gate_a_budget import MAX,expected_config as old_config,normalize
from ada.state.gate_a_pilot_resume_budget import check_unknowns

VERSION='gate-a-stage-plan-v26-recovery'
AUTHORIZATION={'url':'https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6383389818',
               'body_sha256':'a5d9237bfc9aab5a5fd98549cd32ce29fe511e4fc8a2d1b0b544ddb8d5906f63'}
PRIOR_PLAN_SHA256='80794479bb41b8ea2df74724afc50c7ed289e2446a84bf2f8c9d8d7e1313c5c7'
PLAN_SHA256='fcb7d2e63195541f8afe85a44152019075c3d610255f2e8024b226279877c446'
BASELINE=(316,1779315,887427,16383618)
PARENT='ed3b120fae64436c9b6ad75fe3672653'
SNAPSHOT='16c92d46e15d7daf2e2322fb69b34483bcab32f47d8563042328cc7f6194774b'
AMOUNT=Reservation(61440,8202,1032552)
WINDOW='approved_recovery'


def expected_config():return dict(old_config(MAX),version=VERSION)


def upgrade_plan(previous):
    if hashlib.sha256(json.dumps(previous,sort_keys=True).encode()).hexdigest()!=PRIOR_PLAN_SHA256:
        raise ValueError('recovery_prior_plan_changed')
    p=copy.deepcopy(previous)
    p.update(version=VERSION,max_runs=33,model=MAX,max_proposals_per_run=14,max_owner_calls_per_run=2,
        max_tool_calls_per_run=40,max_sandbox_attempts_per_run=1,format_repairs=1,gate_corrections=1,
        max_input_bytes=60000,max_input_tokens=61440,max_output_tokens=8192,timeout_seconds=180,
        reservation_policy='v26_single_recovery',max_reservation_per_call_micros=AMOUNT.cost_micros,
        budget_baseline=dict(zip(('calls','input_tokens','output_tokens','occupied_cost_micros'),BASELINE),runs=32),
        window_incremental_cost_caps={WINDOW:22000000-BASELINE[3]},
        all_call_reservations_micros=16*AMOUNT.cost_micros,
        boundary='One new run, sixteen shared requests; original CNY22 cap and unknown reserves retained. No automatic extension.')
    p['limits']={'stage':dict(calls=332,input_tokens=BASELINE[1]+16*61440,
          output_tokens=BASELINE[2]+16*8202,cost_micros=22000000),
        **{s:dict(calls=16,input_tokens=16*61440,output_tokens=16*8202,cost_micros=22000000-BASELINE[3])
           for s in ('run','requirement')}}
    return p


def amend(ledger,new_plan,evidence):
    if evidence!=AUTHORIZATION or new_plan!=upgrade_plan(ledger.plan):raise ValueError('invalid_recovery_amendment')
    previous=json.dumps(ledger.plan,sort_keys=True);encoded=json.dumps(new_plan,sort_keys=True)
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();check_unknowns(ledger)
        if ledger.usage()!=BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]!=32:
            raise ValueError('recovery_historical_baseline_changed')
        if BASELINE[3]+AMOUNT.cost_micros>22000000:raise ValueError('recovery_reservation_unfunded')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (previous,encoded,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(encoded,))
    ledger.plan=json.loads(encoded)


def run_model(ledger,manifest):
    if (normalize(manifest.get('plan'))!=normalize(ledger.plan)
            or manifest.get('budget_window')!=WINDOW or manifest.get('recovery_authorization')!=AUTHORIZATION
            or normalize(manifest.get('model_config'))!=expected_config()
            or manifest.get('recovery_review')!='requirement-recovery-v1'
            or any(manifest.get(k) is not True for k in ('independent_acceptance_required',
                'execute_approved_plan','candidate_revalidate_before_review','clause_requirement_review',
                'requirement_analysis','requirement_traceability','clause_drafting'))
            or manifest.get('candidate_lineage',{}).get('parent_run_id')!=PARENT
            or manifest['candidate_lineage'].get('candidate_snapshot_sha256')!=SNAPSHOT):
        raise ValueError('recovery_run_config_not_authorized')
    return expected_config(),WINDOW


def register(ledger,manifest):
    run_model(ledger,manifest);check_unknowns(ledger)
    if any(json.loads(r[0]).get('budget_window')==WINDOW for r in ledger.db.execute('SELECT manifest FROM runs')):
        raise ValueError('recovery_window_already_registered')


def pricing(ledger,run_id,manifest,request_id,role,amount):
    config,window=run_model(ledger,manifest);check_unknowns(ledger)
    if amount!=AMOUNT or role not in {'ada','planning_owner'}:raise ValueError('recovery_request_reservation_mismatch')
    rows=ledger.db.execute('SELECT id,role,error FROM requests WHERE run_id=?',(run_id,)).fetchall()
    if ':format:' in request_id:
        if not request_id.endswith(':format:1') or any(':format:' in r[0] for r in rows):
            raise ValueError('recovery_format_limit')
        parent=ledger.request(request_id[:-9])
        if not parent or parent['run_id']!=run_id or parent['role']!=role or parent['status']!='SETTLED' or parent['error']!='invalid_proposal':
            raise ValueError('recovery_format_parent_required')
    elif sum(r[1]==role and ':format:' not in r[0] for r in rows)>=(14 if role=='ada' else 2):
        raise ValueError('recovery_role_limit')
    return request_id,json.dumps(config,sort_keys=True),window
