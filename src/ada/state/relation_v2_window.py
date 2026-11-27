"""One approved v2 window on the unchanged cumulative stage history."""
import copy
import json
from datetime import datetime, timezone

from ada.state import relation_budget as b
from ada.state.relation_schema_recovery import FAILED as PRIOR_FAILED

AUTHORIZATION = {
    'url': 'https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6388275253',
    'body_sha256': 'b2be54aaa5245c82cfafdf62788d2725303625f504491b4254c0693d6610f199'}
PRIOR_PLAN_SHA256 = '643a31834a0820443690913af9e0904e20b7b7ef5465291d8570262a9d2253d8'
BASELINE = (387, 2144194, 1152935, 21899892)
FAILED = dict(PRIOR_FAILED, **{b.RECOVERY: (
    'd18993f849554f7b879df07581ae8065', 0,
    '6ecad75c8bc9c7144087f8418517fab75d82628555abfc2866f5994bf1d65017')})
UNITS = (b.V2_CAL, *b.PROTECTED, b.FULL)


def upgrade_plan(previous):
    if b.sha(previous) != PRIOR_PLAN_SHA256:
        raise ValueError('relation_v2_prior_plan_changed')
    p = copy.deepcopy(previous)
    p.update(max_runs=58, format_repairs=0, relation_v2_authorization=AUTHORIZATION,
        relation_v2_baseline=dict(zip(('calls', 'input_tokens', 'output_tokens', 'occupied_cost_micros'), BASELINE), runs=46),
        relation_v2_remaining_reservations_micros=sum(b.cost(u) for u in UNITS),
        boundary=previous['boundary'] + ' Owner-approved v2 window supersedes unused experiment slots: '
        'one 5-call calibration, 6 paired runs, 4 diagnostics, conditional 11-call full scope. '
        'No correction, retry or restart; CNY40 and 439 requests unchanged.')
    p['input_schedule'][b.V2_CAL] = list(b.CAPS)
    p['window_incremental_cost_caps'][b.V2_CAL] = b.cost(b.V2_CAL)
    return p


def check_failed(ledger):
    results = {r[0]: r[1:] for r in ledger.db.execute('SELECT * FROM relation_results')}
    if any(results.get(u) != row for u, row in FAILED.items()):
        raise ValueError('relation_v2_failed_receipts_changed')


def amend(ledger, new_plan, evidence):
    if evidence != AUTHORIZATION or new_plan != upgrade_plan(ledger.plan):
        raise ValueError('invalid_relation_v2_amendment')
    old = json.dumps(ledger.plan, sort_keys=True)
    new = json.dumps(new_plan, sort_keys=True)
    with ledger.sender_guard(), ledger.transaction():
        ledger._check_plan(); b.check_unknowns(ledger); check_failed(ledger)
        if ledger.usage() != BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0] != 46:
            raise ValueError('relation_v2_historical_baseline_changed')
        previous = [json.loads(r[0]) for r in ledger.db.execute('SELECT manifest FROM runs')]
        if any(m.get('budget_window') in UNITS for m in previous):
            raise ValueError('relation_v2_window_already_started')
        if ledger.usage()[3] + b.cost(b.V2_CAL) + b.remaining_protected(ledger) > 40000000:
            raise ValueError('relation_v2_window_unfunded')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old, new, json.dumps(evidence, sort_keys=True), datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1', (new,))
    ledger.plan = json.loads(new)


def check_registration(ledger, manifest, previous):
    check_failed(ledger)
    if any(m.get('budget_window') in (*b.PROTECTED, b.FULL) for m in previous):
        raise ValueError('relation_v2_window_already_started')
    old = {m['relation_workflow_freeze'] for m in previous if m.get('budget_window') in FAILED}
    if manifest['relation_workflow_freeze'] in old:
        raise ValueError('relation_v2_requires_new_freeze')
    if ledger.usage()[3] + b.remaining_protected(ledger) + b.cost(b.V2_CAL) > 40000000:
        raise ValueError('relation_v2_window_unfunded')
