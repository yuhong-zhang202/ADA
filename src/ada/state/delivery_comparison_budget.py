"""Finite B/C comparison on the original cumulative ledger, never a reset."""
import copy
import hashlib
import json
from datetime import datetime, timezone

from ada.state.control import Reservation
from ada.state.gate_a_budget import PLUS, expected_config as old_config, normalize
from ada.state.gate_a_pilot_budget import check_unknowns

VERSION = 'gate-a-stage-plan-v28-delivery-comparison'
AUTHORIZATION = {'url': 'https://github.com/yuhong-zhang202/ADA/issues/32#issuecomment-6385051290',
    'body_sha256': 'c7c89b5128b88084469652e5cbe2f57bef5d3010278b61c71c6b47e3c0e9a662'}
PRIOR_PLAN_SHA256 = 'fcb7d2e63195541f8afe85a44152019075c3d610255f2e8024b226279877c446'
BASELINE = (330, 1911849, 935181, 19693170)
AMOUNT = Reservation(100000, 12298, 298384)
FORMAL = ('D-B', 'D-C', 'V1-C', 'V1-B', 'V2-B', 'V2-C', 'V1R-C', 'V1R-B')
UNITS = {**{u: (5 if u.endswith('-B') else 8) for u in FORMAL}, 'calibration': 10, 'calibration-retry': 8}
# No retry is admitted speculatively. A concrete failed calibration must first
# receive an offline diagnosis, tested mechanism fix and dedicated review. That
# reviewed follow-up changes this fail-closed receipt, hence the frozen code.
# It must never be populated from a model response or a CLI flag.
REVIEWED_CALIBRATION_REPAIR = {'run_id': '506723535e464921b4dd67b144f7b11e', 'receipt_sha256': 'a060261c494cb9236898ecbcafb8a2ce6a507a9d5b9877be4500525cdb289d81', 'prior_freeze': '09a5572fababa45b8e1ebf3bdf085cc41884d28359ed701f9bc8d149cb13fbb1', 'classification': 'verified_workflow_defect', 'diagnosis_sha256': '4f8759d8ad244b750ed1c29041a61898b6e5f3b537e3bfee7a49bdefe844bc36', 'offline_test_sha256': 'a0a9ef8bea63968d06c50fd49a98d249136bfd8283f970d113fba409713dbaf2', 'dedicated_review_sha256': '11de5b9191b84cf6e18bd7e11f304ec2127cfb69d70222da175ee01681935e36'}


def expected_config(seed=1729):
    if seed not in {1729, 1730}: raise ValueError('comparison_seed_invalid')
    value = dict(old_config(PLUS), version=VERSION, timeout_seconds=360,
        max_input_bytes=98304, max_input_tokens=100000, max_output_tokens=12288)
    value['provider_parameters'][-1] = ['seed', seed]
    return value


def upgrade_plan(previous):
    if hashlib.sha256(json.dumps(previous, sort_keys=True).encode()).hexdigest() != PRIOR_PLAN_SHA256:
        raise ValueError('comparison_prior_plan_changed')
    p = copy.deepcopy(previous)
    p.update(version=VERSION, budget_cny='40.00', model=PLUS, max_runs=43,
        max_proposals_per_run=8, max_owner_calls_per_run=0, max_tool_calls_per_run=8,
        max_sandbox_attempts_per_run=0, format_repairs=2, gate_corrections=0,
        max_input_bytes=98304, max_input_tokens=100000, max_output_tokens=12288,
        timeout_seconds=360, input_price_cny_per_million='2.00', output_price_cny_per_million='8.00',
        price_checked_date='2026-10-24', reservation_policy='v28_protect_all_formal_slots',
        max_reservation_per_call_micros=AMOUNT.cost_micros,
        budget_baseline=dict(zip(('calls','input_tokens','output_tokens','occupied_cost_micros'), BASELINE), runs=33),
        window_incremental_cost_caps={u: n*AMOUNT.cost_micros for u,n in UNITS.items()},
        all_call_reservations_micros=62*AMOUNT.cost_micros,
        boundary='CNY40 cumulative; 8 formal runs, at most 2 calibration runs, 70 new requests. '
            'No formal restart. Protect every unconsumed formal request before any calibration request.')
    p['limits'] = {'stage': dict(calls=400, input_tokens=BASELINE[1]+70*100000,
        output_tokens=BASELINE[2]+70*12298, cost_micros=40000000),
        **{scope: dict(calls=10,input_tokens=10*100000,output_tokens=10*12298,cost_micros=10*298384)
           for scope in ('run','requirement')}}
    return p


def amend(ledger, new_plan, evidence):
    if evidence != AUTHORIZATION or new_plan != upgrade_plan(ledger.plan):
        raise ValueError('invalid_comparison_amendment')
    previous = json.dumps(ledger.plan, sort_keys=True)
    encoded = json.dumps(new_plan, sort_keys=True)
    with ledger.sender_guard(), ledger.transaction():
        ledger._check_plan(); check_unknowns(ledger)
        if ledger.usage() != BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0] != 33:
            raise ValueError('comparison_historical_baseline_changed')
        if BASELINE[3]+62*AMOUNT.cost_micros > 40000000:
            raise ValueError('comparison_base_window_unfunded')
        ledger.db.execute('CREATE TABLE IF NOT EXISTS comparison_results '
            '(unit TEXT PRIMARY KEY, run_id TEXT UNIQUE NOT NULL, complete INTEGER NOT NULL, receipt_sha256 TEXT NOT NULL)')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (previous, encoded, json.dumps(evidence, sort_keys=True), datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1', (encoded,))
    ledger.plan = json.loads(encoded)


def run_model(ledger, manifest):
    if manifest.get('relation_reasoning') is not None:
        raise ValueError('comparison_relation_mode_not_authorized')
    unit = manifest.get('budget_window')
    if unit not in UNITS: raise ValueError('comparison_unit_required')
    arm = 'C' if unit.startswith('calibration') else unit[-1]
    seed = 1730 if unit.startswith('V1R-') else 1729
    p = copy.deepcopy(ledger.plan); p['max_proposals_per_run'] = 8 if arm == 'C' else 5
    if (normalize(manifest.get('plan')) != normalize(p)
            or normalize(manifest.get('model_config')) != expected_config(seed)
            or manifest.get('comparison_authorization') != AUTHORIZATION
            or manifest.get('reference_delivery', {}).get('arm') != arm
            or manifest.get('reference_delivery', {}).get('version') != 'reference-delivery-v1'
            or manifest.get('validation_scope') != {'deep_clause_ids': ['S1','S2']}
            or not isinstance(manifest.get('comparison_freeze'), str) or len(manifest['comparison_freeze']) != 64
            or any(manifest.get(k) is not True for k in ('requirement_analysis','requirement_traceability',
                'clause_drafting','clause_requirement_review'))
            or manifest.get('candidate_lineage')):
        raise ValueError('comparison_run_config_not_authorized')
    return expected_config(seed), unit


def register(ledger, manifest):
    _, unit = run_model(ledger, manifest); check_unknowns(ledger)
    previous = [json.loads(r[0]) for r in ledger.db.execute('SELECT manifest FROM runs')]
    if any(m.get('budget_window') == unit for m in previous):
        raise ValueError('comparison_unit_already_registered')
    if unit == 'calibration-retry':
        row = ledger.db.execute('SELECT complete FROM comparison_results WHERE unit=?', ('calibration',)).fetchone()
        if not row or row[0]: raise ValueError('comparison_retry_requires_incomplete_calibration')
        if ledger.usage()[3] + (52+UNITS[unit])*AMOUNT.cost_micros > 40000000:
            raise ValueError('comparison_retry_window_unfunded')
        if any(m.get('budget_window') in FORMAL for m in previous):
            raise ValueError('comparison_calibration_closed_after_formal_start')
        original = next(m for m in previous if m.get('budget_window') == 'calibration')
        receipt = ledger.db.execute('SELECT run_id,receipt_sha256 FROM comparison_results WHERE unit=?',
            ('calibration',)).fetchone()
        repair = REVIEWED_CALIBRATION_REPAIR
        if (not isinstance(repair, dict)
                or repair.get('run_id') != receipt[0] or repair.get('receipt_sha256') != receipt[1]
                or repair.get('prior_freeze') != original['comparison_freeze']
                or manifest['comparison_freeze'] == original['comparison_freeze']
                or repair.get('classification') != 'verified_workflow_defect'
                or any(not isinstance(repair.get(k),str) or len(repair[k]) != 64
                    or any(c not in '0123456789abcdef' for c in repair[k])
                    for k in ('diagnosis_sha256','offline_test_sha256','dedicated_review_sha256'))):
            raise ValueError('comparison_retry_requires_reviewed_mechanism_fix')
    if unit in FORMAL:
        completed={r[0] for r in ledger.db.execute("SELECT run_id FROM comparison_results WHERE unit LIKE 'calibration%' AND complete=1")}
        calibrated=[json.loads(row[0]) for row in ledger.db.execute('SELECT manifest FROM runs WHERE id IN ('+
            ','.join('?' for _ in completed)+')',tuple(completed))] if completed else []
        if not any(m.get('comparison_freeze')==manifest['comparison_freeze'] for m in calibrated):
            raise ValueError('comparison_calibration_required')
        preceding = set(FORMAL[:FORMAL.index(unit)])
        finished = {r[0] for r in ledger.db.execute('SELECT unit FROM comparison_results')}
        if not preceding <= finished: raise ValueError('comparison_formal_order')
        if any(m.get('budget_window') in FORMAL and m.get('comparison_freeze') != manifest['comparison_freeze'] for m in previous):
            raise ValueError('comparison_formal_freeze_changed')


def pricing(ledger, run_id, manifest, request_id, role, amount):
    config, unit = run_model(ledger, manifest); check_unknowns(ledger)
    if role != 'ada' or amount != AMOUNT: raise ValueError('comparison_request_reservation_mismatch')
    rows = ledger.db.execute('SELECT id,error,status FROM requests WHERE run_id=?', (run_id,)).fetchall()
    if len(rows) >= UNITS[unit]: raise ValueError('comparison_unit_exhausted')
    if ledger.db.execute('SELECT 1 FROM comparison_results WHERE run_id=?', (run_id,)).fetchone():
        raise ValueError('comparison_terminal_run')
    if ':format:' in request_id:
        if not unit.startswith('calibration') or not request_id.endswith(':format:1'):
            raise ValueError('comparison_format_not_allowed')
        count = ledger.db.execute("SELECT count(*) FROM requests r JOIN request_pricing p ON p.request_id=r.id "
            "WHERE p.budget_window LIKE 'calibration%' AND r.id LIKE '%:format:%'").fetchone()[0]
        if count >= 2: raise ValueError('comparison_format_limit')
        parent = ledger.request(request_id[:-9])
        if (not parent or parent['run_id'] != run_id or parent['status'] != 'SETTLED'
                or parent['error'] != 'invalid_proposal'):
            raise ValueError('comparison_format_parent_required')
    elif any(error for _,error,_ in rows):
        # A previously corrected invalid shape is the sole exception.
        ids = {rid for rid,_,_ in rows}
        if any(error and not (error == 'invalid_proposal' and rid+':format:1' in ids)
               for rid,error,_ in rows): raise ValueError('comparison_failed_request_no_retry')
    counts = dict(ledger.db.execute('SELECT p.budget_window,count(*) FROM requests r '
        'JOIN request_pricing p ON p.request_id=r.id GROUP BY p.budget_window').fetchall())
    remaining = sum(max(0,UNITS[u]-counts.get(u,0)) for u in FORMAL) - int(unit in FORMAL)
    if ledger.usage()[3] + (remaining+1)*AMOUNT.cost_micros > 40000000:
        raise ValueError('comparison_formal_reserve_unfunded')
    return request_id, json.dumps(config, sort_keys=True), unit


def record_terminal(ledger, run_id, complete, receipt_sha256):
    with ledger.transaction():
        ledger._check_plan()
        manifest = json.loads(ledger.db.execute('SELECT manifest FROM runs WHERE id=?', (run_id,)).fetchone()[0])
        _, unit = run_model(ledger, manifest)
        if type(complete) is not bool or len(receipt_sha256) != 64: raise ValueError('comparison_receipt_invalid')
        value = (unit,run_id,int(complete),receipt_sha256)
        row = ledger.db.execute('SELECT * FROM comparison_results WHERE unit=?', (unit,)).fetchone()
        if row and row != value: raise ValueError('comparison_receipt_changed')
        ledger.db.execute('INSERT OR IGNORE INTO comparison_results VALUES(?,?,?,?)', value)
