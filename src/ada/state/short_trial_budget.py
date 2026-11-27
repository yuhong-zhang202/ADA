"""One approved diagnostic on the original ledger. Historical requests are sealed."""
import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ada.state import priority_delivery_budget as policy, priority_delivery_runtime as prior
from ada.state.control import Reservation

VERSION = 'gate-a-stage-plan-v31-isolated-qualification'
BASE = '42caaea6a190fd0d405e9c835f467be29eb1645b'
CASE = '8e78fccc49c36d156d57eb28441ae5c0fc64d2aa3812e336b62b378e4fb531df'
SOURCE = 'eca660fb71c65fa47769f26f085515690e31e2ebc2975e3b63537d0da5c4c241'
CORPUS = 'ec22f10122928fa2a0e5877bd1202307f582adaf5acbb7c22b1a6fb7a731b8cd'
GRANTS = 'e7c2b4387ab500e28b057cbcecf3071908d38b5d5e2ffe1ee3bb98eaa77e94a5'
RUBRIC = 'a185f6d27c856a7d55d17a9ea29cec6e8df12e9ad6f23075cc501418c8cb2c74'
CAPS = {'ada:0':20000, 'ada:0:contract:1':120000, 'ada:1':100000, 'ada:2':100000}
BASELINE = dict(runs=65, requests=430, input_tokens=2299703, output_tokens=1325873, occupied_micros=23594414,
                plan_sha256='a23a872d9951c458a3ea13d85064870e0db0aea0f53fcb9460af53654f19dc1f',
                ledger_fingerprint='2da0af30ef96c5434e2ea3ee27111f00e6d83ad659b70ca8da39a1c119116399')
APPROVAL = '2026-11-27 同意这一个新案例，65 至 66 次运行，4 次千问调用，新增至多 1.073536 元。'


def budget(previous, snapshot, run, review):
    if (previous.get('version') != prior.VERSION or previous['max_runs'] != 65
            or {k:snapshot.get(k) for k in BASELINE} != BASELINE
            or hashlib.sha256(json.dumps(previous, sort_keys=True).encode()).hexdigest() != BASELINE['plan_sha256']
            or not isinstance(run, str) or not re.fullmatch('[0-9a-f]{32}',run)):
        raise ValueError('diagnostic_original_baseline_required')
    policy.check_unknowns(snapshot['unknowns'])
    amounts = [policy.amount(c) for c in CAPS.values()]
    limit = {key:sum(row[key] for row in amounts) for key in amounts[0]}
    if limit['cost_micros'] != 1073536 or BASELINE['occupied_micros']+limit['cost_micros']+15236976 > 41000000:
        raise ValueError('diagnostic_budget_changed')
    limit['calls'] = len(amounts)
    result = copy.deepcopy(previous)
    total = dict(zip(('calls','input_tokens','output_tokens','cost_micros'),
                     (snapshot['requests'],snapshot['input_tokens'],snapshot['output_tokens'],snapshot['occupied_micros'])))
    stage = {key:total[key]+count for key,count in limit.items()}
    if any(amount > previous['limits']['stage'][key] for key,amount in stage.items()):
        raise ValueError('diagnostic_exceeds_existing_stage_limits')
    result.update(version=VERSION, max_runs=66, limits=dict(stage=stage,run=limit,requirement=limit),
                  short_trial=dict(run=run,case=CASE,approval=APPROVAL,review=review,baseline=snapshot))
    return result


def authority(ledger, store=None):
    auth = getattr(ledger, '_short_trial', None)
    db = next(row[2] for row in ledger.db.execute('PRAGMA database_list') if row[1]=='main')
    from scripts.run_short_link_diagnostic import Admission
    if (type(auth) is not Admission or Path(db).resolve()!=prior.SELECTION_LEDGER_PATH.resolve()
            or auth.store.directory.parent.resolve()!=prior.SELECTION_RUNS_DIRECTORY.resolve()
            or (store is not None and store is not auth.store)):
        raise PermissionError('diagnostic_original_ledger_and_journal_required')
    auth.check()
    return auth


def amend(ledger, plan, evidence):
    auth = authority(ledger)
    with ledger.sender_guard(), ledger.transaction():
        ledger._check_plan()
        snapshot = prior.snapshot(ledger)
        if evidence != auth.review or plan != budget(ledger.plan, snapshot, auth.store.run_id, auth.review):
            raise ValueError('diagnostic_frozen_amendment_required')
        before, after = (json.dumps(p,sort_keys=True) for p in (ledger.plan,plan))
        ledger.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
                          (before,after,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
        ledger.db.execute('UPDATE plan SET body=? WHERE singleton=1',(after,))
    ledger.plan = json.loads(after)


def verify_history(ledger):
    record = ledger.plan['short_trial']
    old = ledger.db.execute('SELECT previous_plan FROM plan_amendments WHERE new_plan=?',
                            (json.dumps(ledger.plan,sort_keys=True),)).fetchone()
    if not old or ledger.plan != budget(json.loads(old[0]), record['baseline'], record['run'], record['review']):
        raise ValueError('diagnostic_amendment_changed')
    prior._verify_snapshot_rows(ledger,record['baseline'],old[0])


def register(ledger, run, manifest, store):
    auth = authority(ledger,store)
    if ledger.plan['short_trial']['run'] != run or auth.store.run_id != run or manifest != auth.initial()['manifest']:
        raise ValueError('diagnostic_single_frozen_run_required')


def request_config(ledger, run, request):
    if run != ledger.plan['short_trial']['run']:
        historical = ledger.request(request)
        if not historical or historical['run_id'] != run or historical['status'] != 'SETTLED':
            raise ValueError('diagnostic_historical_run_sealed')
        row = ledger.db.execute('SELECT model_config FROM request_pricing WHERE request_id=?',(request,)).fetchone()
        if row:
            return json.loads(row[0])
        manifest = ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(run,)).fetchone()
        return json.loads(manifest[0])['model_config']
    prefix = run+':'
    if not isinstance(request,str) or not request.startswith(prefix) or request[len(prefix):] not in CAPS:
        raise ValueError('diagnostic_four_slots_only')
    return prior.expected_config(CAPS[request[len(prefix):]])


def pricing(ledger, run, manifest, request, role, requirement, projection, amount):
    auth = authority(ledger)
    if not ledger._sender_guard_active or role!='ada' or requirement!='requirements':
        raise PermissionError('diagnostic_bounded_sender_required')
    if run != ledger.plan['short_trial']['run'] or manifest != auth.initial()['manifest']:
        raise ValueError('diagnostic_single_frozen_run_required')
    suffix = request.removeprefix(run+':')
    config = request_config(ledger,run,request)
    policy.check_unknowns(prior.unknowns(ledger))
    if ledger.db.execute("SELECT 1 FROM requests WHERE status='PENDING'").fetchone():
        raise ValueError('diagnostic_unsettled_request')
    for required in {'ada:0':(), 'ada:0:contract:1':('ada:0',),
                     'ada:1':('ada:0',), 'ada:2':('ada:0','ada:1')}[suffix]:
        row = ledger.request(run+':'+required)
        if not row or row['status']!='SETTLED':
            raise ValueError('diagnostic_preceding_slot_unsettled')
    if amount != Reservation(**policy.amount(CAPS[suffix])) or projection != auth.projection(suffix):
        raise ValueError('diagnostic_bounded_projection_required')
    return request, json.dumps(config,sort_keys=True), 'short-link-and-draft-diagnostic'
