"""One owner-approved extra calibration; original history and CNY40 stay intact."""
import copy
import json
from datetime import datetime, timezone

from ada.state import relation_budget as b

AUTHORIZATION = {
    'url':'https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6387879830',
    'body_sha256':'15695772ec96b3b37043cbbfee81e0ae4452c056e5baf993dffcdbd228bdb6d5'}
PRIOR_PLAN_SHA256 = '9ecba6c89c6260ff10514d61566badf4182a4f73c2e69f24922810d9cdffcec5'
BASELINE = (386,2142654,1148603,21862156)
FAILED = {
    b.CAL:('4de81f7821f44be1b0b2ccfc1468fdc2',0,'6e8c999620ce7b41868d7a81cbef1e43815f79f59384d6bb6b22689f97c105c2'),
    b.RETRY:('a143144462834b04b1438000fc5e8eb2',0,'910cbcf88a75f1bdf4c0ad687b78c1f2651b3c9dd9bf70a4ff6a3359f64889d2')}


def upgrade_plan(previous):
    if b.sha(previous)!=PRIOR_PLAN_SHA256:raise ValueError('schema_recovery_prior_plan_changed')
    p=copy.deepcopy(previous)
    p.update(max_runs=57,schema_recovery_authorization=AUTHORIZATION,
        schema_recovery_baseline=dict(zip(('calls','input_tokens','output_tokens','occupied_cost_micros'),BASELINE),runs=45),
        boundary=previous['boundary']+' Owner-approved schema recovery adds exactly one 5-call calibration; '
        'no format correction or retry. Cumulative 439 requests and CNY40 unchanged.')
    p['input_schedule'][b.RECOVERY]=list(b.CAPS)
    p['window_incremental_cost_caps'][b.RECOVERY]=b.cost(b.RECOVERY)
    p['schema_recovery_remaining_reservations_micros']=sum(b.cost(u) for u in (b.RECOVERY,*b.PROTECTED,b.FULL))
    return p


def check_failed(ledger):
    results={r[0]:r[1:] for r in ledger.db.execute('SELECT * FROM relation_results')}
    if any(results.get(u)!=row for u,row in FAILED.items()):
        raise ValueError('schema_recovery_failed_receipts_changed')


def amend(ledger,new_plan,evidence):
    if evidence!=AUTHORIZATION or new_plan!=upgrade_plan(ledger.plan):
        raise ValueError('invalid_schema_recovery_amendment')
    old=json.dumps(ledger.plan,sort_keys=True);new=json.dumps(new_plan,sort_keys=True)
    with ledger.sender_guard(),ledger.transaction():
        ledger._check_plan();b.check_unknowns(ledger);check_failed(ledger)
        if ledger.usage()!=BASELINE or ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]!=45:
            raise ValueError('schema_recovery_historical_baseline_changed')
        prior=[json.loads(r[0]) for r in ledger.db.execute('SELECT manifest FROM runs')]
        if any(m.get('budget_window') in (*b.PROTECTED,b.FULL,b.RECOVERY) for m in prior):
            raise ValueError('schema_recovery_window_already_started')
        if ledger.usage()[3]+b.cost(b.RECOVERY)+b.remaining_protected(ledger)>40000000:
            raise ValueError('schema_recovery_window_unfunded')
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
            (old,new,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(new,))
    ledger.plan=json.loads(new)


def check_registration(ledger,manifest,previous,results):
    check_failed(ledger)
    if any(m.get('budget_window') in (*b.PROTECTED,b.FULL) for m in previous):
        raise ValueError('schema_recovery_window_already_started')
    old={m['relation_workflow_freeze'] for m in previous if m.get('budget_window') in FAILED}
    if manifest['relation_workflow_freeze'] in old:
        raise ValueError('schema_recovery_requires_new_freeze')
    if ledger.usage()[3]+b.remaining_protected(ledger)+b.cost(b.RECOVERY)>40000000:
        raise ValueError('schema_recovery_window_unfunded')
