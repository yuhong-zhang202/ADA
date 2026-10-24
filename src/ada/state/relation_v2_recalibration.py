"""One comprehensively audited v2 recalibration on the unchanged cumulative stage history."""
import copy
import json
from datetime import datetime, timezone

from ada.state import relation_budget as b
from ada.state.relation_v2_window import FAILED as PRIOR_FAILED

AUTHORIZATION = {
    'url': 'https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6388582986',
    'body_sha256': '7e30ddf7c2d3218871bc2e113c9300a9d79780d7de574116193e2928a36dd1ac'}
PRIOR_PLAN_SHA256 = '910189c9c3aae43029745ebf2ddb0ff94fa46bb5caa6bf869c0ca43daf6e38d7'
BASELINE = (391, 2157605, 1169246, 22057202)
FAILED = dict(PRIOR_FAILED, **{b.V2_CAL: (
    '8e72a567322f4c74bb98c5e226ee250c', 0,
    'bbb9a3280fe9b3ac87683a05f1b8e2675e8586cf0f8147bdfa1bc685139963e1')})
UNITS = (b.V2_RECAL, *b.PROTECTED, b.FULL)


def upgrade_plan(previous):
    if b.sha(previous) != PRIOR_PLAN_SHA256:
        raise ValueError('relation_recal_prior_plan_changed')
    p = copy.deepcopy(previous)
    p.update(max_runs=59, format_repairs=0, relation_v2_recalibration_authorization=AUTHORIZATION,
        relation_v2_recalibration_baseline=dict(zip(('calls', 'input_tokens', 'output_tokens', 'occupied_cost_micros'), BASELINE), runs=47),
        relation_v2_recalibration_reservations_micros=sum(b.cost(u) for u in UNITS),
        boundary=previous['boundary'] + ' Owner-approved comprehensive v2 recalibration supersedes unused experiment slots: '
        'one 5-call calibration, 6 paired runs, 4 diagnostics, conditional 11-call full scope. '
        'No correction, retry or restart; CNY40 unchanged; finite cumulative 441 requests.')
    p['limits']['stage']['calls'] = 441
    p['input_schedule'][b.V2_RECAL] = list(b.CAPS)
    p['window_incremental_cost_caps'][b.V2_RECAL] = b.cost(b.V2_RECAL)
    return p


def check_failed(ledger):
    results = {r[0]: r[1:] for r in ledger.db.execute('SELECT * FROM relation_results')}
    if any(results.get(u) != row for u, row in FAILED.items()):
        raise ValueError('relation_recal_failed_receipts_changed')


def amend(ledger, new_plan, evidence):
    if evidence != AUTHORIZATION or new_plan != upgrade_plan(ledger.plan):
        raise ValueError('invalid_relation_recal_amendment')
    old = json.dumps(ledger.plan, sort_keys=True)
    new = json.dumps(new_plan, sort_keys=True)
    with ledger.sender_guard(), ledger.transaction():
        ledger._check_plan(); b.check_unknowns(ledger); check_failed(ledger)
        if ledger.usage() != BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0] != 47:
            raise ValueError('relation_recal_historical_baseline_changed')
        previous = [json.loads(r[0]) for r in ledger.db.execute('SELECT manifest FROM runs')]
        if any(m.get('budget_window') in UNITS for m in previous):
            raise ValueError('relation_recal_window_already_started')
        if ledger.usage()[3] + b.cost(b.V2_RECAL) + b.remaining_protected(ledger) > 40000000:
            raise ValueError('relation_recal_window_unfunded')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old, new, json.dumps(evidence, sort_keys=True), datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1', (new,))
    ledger.plan = json.loads(new)


def check_registration(ledger, manifest, previous):
    check_failed(ledger)
    if any(m.get('budget_window') in (*b.PROTECTED, b.FULL) for m in previous):
        raise ValueError('relation_recal_window_already_started')
    old = {m['relation_workflow_freeze'] for m in previous if m.get('budget_window') in FAILED}
    if manifest['relation_workflow_freeze'] in old:
        raise ValueError('relation_recal_requires_new_freeze')
    if ledger.usage()[3] + b.remaining_protected(ledger) + b.cost(b.V2_RECAL) > 40000000:
        raise ValueError('relation_recal_window_unfunded')
