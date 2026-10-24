"""Owner-approved, finite v25 pilot amendment; no workflow or acceptance policy."""
import copy
import hashlib
import json
from datetime import datetime, timezone

from ada.state.control import Reservation
from ada.state.gate_a_budget import MAX, expected_config as previous_config, normalize

VERSION = 'gate-a-stage-plan-v25-rag-pilot'
AUTHORIZATION = {
    'url': 'https://github.com/yuhong-zhang202/ADA/issues/32#issuecomment-6377242159',
    'body_sha256': '503fdd5759385f9cf116ad4bcabdcf5bbf9eca52390616d63defcd8679d1b8a9',
}
PRIOR_PLAN_SHA256 = '7b50b1aa90684965e0676415bb3d0857edd7670046e0732e259aa396e1444b2d'
BASELINE = (314, 1757617, 867461, 15404466)
OLD_UNKNOWNS = {
    '1d777451f3774261a53707a6ef0511d8:ada:0': (114768, None, 'timeout_unknown'),
    '3301180a21464a029e8046ff6256359d:ada:9': (188496, None, 'http_failure'),
}
PARENTS = {'control_resume': {'run_id': '992074cee094459db6bdc6027c50d619', 'state_sha256': '2b8ebbd03f2879b8902015d3226cb47b52dd31dc1acd13695fddbdd091e1dbc5', 'events_sha256': 'c5514be85e299d2975e95e66105ca020d9832cffb47bc8c3e07704a9548d59e1'}, 'enhanced_resume': {'run_id': '3fd71c5e84fc420fa111b82486d385a4', 'state_sha256': '9387e81a1df505e8ea90d6bc92aff571d7dee4e5c8496b68d6887b3359eb5576', 'events_sha256': 'ea21c37143f2c18226bd07db553420b13dbb83a74f33da94b0a442d177d607ad'}}
ARMS = {'control_resume': 1, 'enhanced_resume': 4}
AMOUNT = Reservation(70000, 12298, 1282728)


def expected_config():
    return dict(previous_config(MAX), version=VERSION, max_input_bytes=65536, max_input_tokens=70000,
                max_output_tokens=12288, timeout_seconds=360)


def upgrade_plan(previous):
    encoded = json.dumps(previous, sort_keys=True)
    if hashlib.sha256(encoded.encode()).hexdigest() != PRIOR_PLAN_SHA256:
        raise ValueError('pilot_prior_plan_changed')
    p = copy.deepcopy(previous)
    p.update(version=VERSION, budget_cny='22.00', max_runs=32, model=MAX,
             max_proposals_per_run=6, max_owner_calls_per_run=0, max_tool_calls_per_run=6,
             max_sandbox_attempts_per_run=0, format_repairs=0, gate_corrections=0,
             max_input_bytes=65536, max_input_tokens=70000,
                max_output_tokens=12288, timeout_seconds=360, price_checked_date='2026-10-24',
             input_price_cny_per_million='12.00', output_price_cny_per_million='36.00',
             reservation_policy='v25_two_arm_pilot',
             budget_baseline=dict(zip(('calls','input_tokens','output_tokens','occupied_cost_micros'), BASELINE), runs=30),
             window_incremental_cost_caps={a:n*AMOUNT.cost_micros for a,n in ARMS.items()},
             max_reservation_per_call_micros=AMOUNT.cost_micros,
             all_call_reservations_micros=5*AMOUNT.cost_micros,
             boundary='CNY 22 cumulative; exactly two new arms, at most 1+4 requests; no retries or new UNKNOWN continuation.')
    p['limits'] = {
        'stage': dict(calls=319,input_tokens=BASELINE[1]+5*70000,
                      output_tokens=BASELINE[2]+5*12298,cost_micros=22000000),
        **{scope:dict(calls=4,input_tokens=4*70000,output_tokens=4*12298,cost_micros=4*1282728)
           for scope in ('run','requirement')},
    }
    return p


def check_unknowns(ledger):
    rows=ledger.db.execute("SELECT id,status,reserve_cost,actual_cost,error FROM requests WHERE status NOT IN ('SETTLED','RECONCILED')").fetchall()
    actual={key:(reserve,cost,error) for key,status,reserve,cost,error in rows if status=='UNKNOWN'}
    if len(rows)!=2 or actual!=OLD_UNKNOWNS:
        raise ValueError('pilot_new_or_changed_unknown')


def amend(ledger, new_plan, evidence):
    if evidence!=AUTHORIZATION or new_plan!=upgrade_plan(ledger.plan):
        raise ValueError('invalid_pilot_amendment')
    previous=json.dumps(ledger.plan,sort_keys=True); encoded=json.dumps(new_plan,sort_keys=True)
    with ledger.sender_guard(), ledger.transaction():
        ledger._check_plan()
        check_unknowns(ledger)
        if ledger.usage()!=BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]!=30:
            raise ValueError('pilot_historical_baseline_changed')
        if BASELINE[3]+5*AMOUNT.cost_micros>new_plan['limits']['stage']['cost_micros']:
            raise ValueError('pilot_full_window_unfunded')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
                          (previous,encoded,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(encoded,))
    ledger.plan=json.loads(encoded)


def run_model(ledger, manifest):
    arm=manifest.get('budget_window')
    if arm not in ARMS:
        raise ValueError('pilot_arm_required')
    expected=copy.deepcopy(ledger.plan); expected['max_proposals_per_run']=2+ARMS[arm]
    if (normalize(manifest.get('plan'))!=normalize(expected)
            or normalize(manifest.get('model_config'))!=expected_config()):
        raise ValueError('pilot_run_config_not_authorized')
    if manifest.get('pilot_authorization')!=AUTHORIZATION:
        raise ValueError('pilot_authorization_required')
    parent=PARENTS[arm]
    if manifest.get('pilot_parent')!=parent:
        raise ValueError('pilot_parent_not_pinned')
    return expected_config(), arm


def register(ledger, manifest):
    _,arm=run_model(ledger,manifest)
    prior=[json.loads(row[0]).get('budget_window') for row in ledger.db.execute('SELECT manifest FROM runs')]
    if arm in prior:
        raise ValueError('pilot_arm_already_registered')
    check_unknowns(ledger)
    parent=PARENTS[arm]['run_id']
    rows=ledger.db.execute('SELECT status,error FROM requests WHERE run_id=?',(parent,)).fetchall()
    if rows!=[('SETTLED',None),('SETTLED',None)]:
        raise ValueError('pilot_parent_not_settled')


def pricing(ledger, run_id, manifest, request_id, role, amount):
    config,arm=run_model(ledger,manifest)
    if role!='ada' or amount!=AMOUNT:
        raise ValueError('pilot_request_reservation_mismatch')
    check_unknowns(ledger)
    usage=ledger.usage('run',run_id)
    if usage[0]>=ARMS[arm] or usage[3]+amount.cost_micros>ARMS[arm]*AMOUNT.cost_micros:
        raise ValueError('pilot_arm_exhausted')
    if ledger.db.execute('SELECT 1 FROM requests WHERE run_id=? AND error IS NOT NULL',(run_id,)).fetchone():
        raise ValueError('pilot_failed_arm_no_retry')
    return request_id,json.dumps(config,sort_keys=True),arm
