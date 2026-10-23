"""Owner-approved, finite v24 pilot amendment; no workflow or acceptance policy."""
import copy
import hashlib
import json
from datetime import datetime, timezone

from ada.state.control import Reservation
from ada.state.gate_a_budget import MAX, expected_config as previous_config, normalize

VERSION = 'gate-a-stage-plan-v24-rag-pilot'
AUTHORIZATION = {
    'url': 'https://github.com/yuhong-zhang202/ADA/issues/32#issuecomment-6376891417',
    'body_sha256': '662da5ede94666b142ad1f4eb18e0bcc9171c787834ec24108d5623c2dd2c6ba',
}
PRIOR_PLAN_SHA256 = '4473af2183737853e57216cbca1445e13ee2210bcf001de76df988c8316ff62a'
BASELINE = (310, 1744767, 851530, 14676750)
OLD_UNKNOWNS = {
    '1d777451f3774261a53707a6ef0511d8:ada:0': (114768, None, 'timeout_unknown'),
    '3301180a21464a029e8046ff6256359d:ada:9': (188496, None, 'http_failure'),
}
ARMS = {'control': 3, 'enhanced': 6}
AMOUNT = Reservation(43008, 8202, 811368)


def expected_config():
    return dict(previous_config(MAX), version=VERSION, max_input_bytes=43008, max_input_tokens=43008)


def upgrade_plan(previous):
    encoded = json.dumps(previous, sort_keys=True)
    if hashlib.sha256(encoded.encode()).hexdigest() != PRIOR_PLAN_SHA256:
        raise ValueError('pilot_prior_plan_changed')
    p = copy.deepcopy(previous)
    p.update(version=VERSION, budget_cny='22.00', max_runs=30, model=MAX,
             max_proposals_per_run=6, max_owner_calls_per_run=0, max_tool_calls_per_run=6,
             max_sandbox_attempts_per_run=0, format_repairs=0, gate_corrections=0,
             max_input_bytes=43008, max_input_tokens=43008, price_checked_date='2026-10-24',
             input_price_cny_per_million='12.00', output_price_cny_per_million='36.00',
             reservation_policy='v24_two_arm_pilot',
             budget_baseline=dict(zip(('calls','input_tokens','output_tokens','occupied_cost_micros'), BASELINE), runs=28),
             window_incremental_cost_caps={a:n*AMOUNT.cost_micros for a,n in ARMS.items()},
             max_reservation_per_call_micros=AMOUNT.cost_micros,
             all_call_reservations_micros=9*AMOUNT.cost_micros,
             boundary='CNY 22 cumulative; exactly two new arms, at most 3+6 requests; no retries or new UNKNOWN continuation.')
    p['limits'] = {
        'stage': dict(calls=319,input_tokens=BASELINE[1]+9*43008,
                      output_tokens=BASELINE[2]+9*8202,cost_micros=22000000),
        **{scope:dict(calls=6,input_tokens=6*43008,output_tokens=6*8202,cost_micros=6*811368)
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
        if ledger.usage()!=BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]!=28:
            raise ValueError('pilot_historical_baseline_changed')
        if BASELINE[3]+9*AMOUNT.cost_micros>new_plan['limits']['stage']['cost_micros']:
            raise ValueError('pilot_full_window_unfunded')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
                          (previous,encoded,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(encoded,))
    ledger.plan=json.loads(encoded)


def run_model(ledger, manifest):
    arm=manifest.get('budget_window')
    if arm not in ARMS:
        raise ValueError('pilot_arm_required')
    expected=copy.deepcopy(ledger.plan); expected['max_proposals_per_run']=ARMS[arm]
    if (normalize(manifest.get('plan'))!=normalize(expected)
            or normalize(manifest.get('model_config'))!=expected_config()):
        raise ValueError('pilot_run_config_not_authorized')
    if manifest.get('pilot_authorization')!=AUTHORIZATION:
        raise ValueError('pilot_authorization_required')
    return expected_config(), arm


def register(ledger, manifest):
    _,arm=run_model(ledger,manifest)
    prior=[json.loads(row[0]).get('budget_window') for row in ledger.db.execute('SELECT manifest FROM runs')]
    if arm in prior:
        raise ValueError('pilot_arm_already_registered')
    check_unknowns(ledger)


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
