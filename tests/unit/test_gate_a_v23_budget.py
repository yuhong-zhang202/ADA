"""Cumulative approved raise, immutable model tariffs, and funded windows."""
import copy
import json
from dataclasses import asdict, replace

import pytest

from ada.cli_gate_a import PLAN, PLAN_V21, PLAN_V22, cloud_config, existing_plan
from ada.state.control import Reservation
from ada.state.gate_a_budget import AUTHORIZATION, BASELINE, MAX, PLUS, expected_config
from ada.state.stage import StageLedger


def history(path):
    ledger = StageLedger(path, PLAN_V21)
    for n in range(25):
        ledger.register_run(f'old-run-{n}', {'plan': PLAN_V21})
    # Reproduce the approved aggregate without reading/modifying the real ledger.
    for n in range(276):
        unknown = n < 2
        reserve = 114768 if n == 0 else 188496
        cost = None if unknown else (32078 if n == 275 else 30800)
        ledger.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'old-{n}', f'old-run-{n%25}', 'R', 'ada', f'hash-{n}',
             'UNKNOWN' if unknown else 'SETTLED', 61440, 8202, reserve,
             None if unknown else 100, None if unknown else 3000, cost,
             None if unknown else '{}', 'timeout_unknown' if unknown else None))
    assert ledger.usage()[0] == 276 and ledger.usage()[3] == 8743742
    return ledger


def manifest(model=PLUS, window='plus_validation', selection=None):
    result = {'plan': PLAN, 'model_config': expected_config(model), 'budget_window': window}
    if selection is not None:
        result['model_selection'] = selection
    return result


def selection(source='plus', decision='semantic_requirements_failed'):
    return {'source_run_id': source, 'decision': decision, 'evidence_sha256': 'b'*64,
            'rationale': 'Independent review of the bounded validation after program checks.',
            'program_preconditions_verified': True, 'bounded_revision_completed': True,
            'offline_regression_passed': True}


def request(ledger, run, request_id, model=PLUS, full=False):
    cost = 1032552 if model == MAX else 188496
    ledger.reserve(request_id, run, 'R', 'ada', request_id, Reservation(61440, 8202, cost))
    i, o = (61440, 8202) if full else (100, 100)
    actual = i*(12 if model == MAX else 2) + o*(36 if model == MAX else 8)
    assert ledger.settle(request_id, {'input_tokens': i, 'output_tokens': o}, actual, '{}')


def amended(path):
    ledger = history(path)
    ledger.amend_plan(PLAN, AUTHORIZATION)
    ledger.register_run('plus', manifest())
    return ledger


def test_v23_amendment_retains_entire_history_and_unknown_reservations(tmp_path):
    ledger = history(tmp_path)
    previous = ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()
    usage = ledger.usage()
    stale = StageLedger(tmp_path, PLAN_V21)
    ledger.amend_plan(PLAN, AUTHORIZATION)
    assert ledger.usage() == usage
    assert ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall() == previous
    assert existing_plan(tmp_path) == PLAN
    assert PLAN['max_runs'] == 28 and PLAN['limits']['stage']['calls'] == 340
    assert PLAN['limits']['stage']['cost_micros'] == 20000000
    assert PLAN['max_proposals_per_run'] + PLAN['max_owner_calls_per_run'] + PLAN['format_repairs'] == 32
    with pytest.raises(ValueError, match='stage_plan_changed'):
        stale.register_run('stale', {})
    assert PLAN_V22['budget_cny'] == '10.00' and PLAN_V22['max_runs'] == 26
    stale.close(); ledger.close()


def test_no_new_ledger_baseline_change_or_unapproved_raise(tmp_path):
    with pytest.raises(ValueError, match='v23_requires_original_stage_history'):
        StageLedger(tmp_path/'empty', PLAN)
    ledger = history(tmp_path/'history')
    for key, value in [('budget_cny', '21.00'), ('max_runs', 29), ('model', MAX), ('transport_retries', 1)]:
        changed = copy.deepcopy(PLAN); changed[key] = value
        with pytest.raises(ValueError, match='invalid_plan_amendment'):
            ledger.amend_plan(changed, AUTHORIZATION)
    with pytest.raises(ValueError, match='invalid_plan_amendment'):
        ledger.amend_plan(PLAN, dict(AUTHORIZATION, body_sha256='a'*64))
    ledger.db.execute("UPDATE requests SET actual_cost=actual_cost+1 WHERE id='old-2'")
    with pytest.raises(ValueError, match='v23_historical_baseline_changed'):
        ledger.amend_plan(PLAN, AUTHORIZATION)
    ledger.close()


def test_plus_cannot_spend_max_or_contingency_funds(tmp_path):
    ledger = amended(tmp_path)
    for n in range(10): request(ledger, 'plus', f'p-{n}', full=True)
    before = ledger.usage()
    with pytest.raises(ValueError, match='budget_window_exhausted'):
        request(ledger, 'plus', 'eleventh')
    assert ledger.usage() == before and ledger.request('eleventh') is None
    with pytest.raises(ValueError, match='budget_window_run_already_registered'):
        ledger.register_run('duplicate-plus', manifest())
    ledger.close()


def test_switch_requires_current_plus_validation_evidence(tmp_path):
    ledger = amended(tmp_path)
    for record in [None, selection(source='old-run-1'), selection(decision='transport_failure')]:
        with pytest.raises(ValueError):
            ledger.register_run('max', manifest(MAX, 'continuation', record))
    request(ledger, 'plus', 'plus-one')
    bad = selection(); bad['bounded_revision_completed'] = False
    with pytest.raises(ValueError, match='max_switch_evidence_required'):
        ledger.register_run('max', manifest(MAX, 'continuation', bad))
    ledger.register_run('max', manifest(MAX, 'continuation', selection()))
    request(ledger, 'max', 'max-one', MAX)
    assert json.loads(ledger.db.execute('SELECT model_config FROM request_pricing WHERE request_id=?', ('max-one',)).fetchone()[0]) == expected_config(MAX)
    assert ledger.request('max-one')['reserve_cost'] == 1032552
    assert ledger.request('max-one')['actual_cost'] == 4800
    assert ledger.request('old-0')['status'] == 'UNKNOWN'
    ledger.close()


def test_wrong_tariff_and_model_fail_before_transport_and_replay(tmp_path, monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
    ledger = amended(tmp_path)
    monkeypatch.setenv('DASHSCOPE_BASE_URL', 'https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1')
    cfg = cloud_config()
    assert asdict(cfg)['input_price_micros_per_million'] == 2000000
    assert cloud_config(MAX).estimated_cost_micros(61440, 8202) == 1032552
    class NeverSend:
        def post(self, *_): pytest.fail('Changed model or tariff reached transport')
    for changed in [replace(cfg, model_id=MAX), replace(cfg, input_price_micros_per_million=1), replace(cfg, temperature=.5)]:
        model = StageAccountedModel(ReadinessModel(changed, NeverSend()), ledger, 'plus', lambda: None)
        with pytest.raises(ValueError, match='request_model_config_changed'):
            model.propose({}, 'blocked', 'R')
    with pytest.raises(ValueError, match='request_tariff_reservation_mismatch'):
        ledger.reserve('cheap', 'plus', 'R', 'ada', 'h', Reservation(61440, 8202, 10))
    request(ledger, 'plus', 'one')
    with pytest.raises(ValueError, match='run_manifest_changed'):
        ledger.register_run('plus', manifest(MAX))
    ledger.close()


def test_contingency_requires_repair_evidence_and_all_windows_share_stage_cap(tmp_path):
    ledger = amended(tmp_path)
    request(ledger, 'plus', 'p')
    ledger.register_run('max', manifest(MAX, 'continuation', selection()))
    for n in range(8): request(ledger, 'max', f'm{n}', MAX, full=True)
    with pytest.raises(ValueError, match='budget_window_exhausted'):
        request(ledger, 'max', 'ninth', MAX, full=True)
    bad = selection('max', 'final_repair'); bad['offline_regression_passed'] = False
    with pytest.raises(ValueError, match='final_repair_evidence_required'):
        ledger.register_run('final', manifest(MAX, 'final_repair', bad))
    ledger.register_run('final', manifest(MAX, 'final_repair', selection('max', 'final_repair')))
    for n in range(2): request(ledger, 'final', f'f{n}', MAX, full=True)
    before = ledger.usage()
    with pytest.raises(ValueError, match='budget_window_exhausted'):
        request(ledger, 'final', 'over', MAX, full=True)
    assert before[3] < 20000000 and ledger.usage() == before
    assert ledger.usage()[0] < 340  # Slots never promise funds.
    with pytest.raises(ValueError, match='stage_run_limit'):
        ledger.register_run('fourth', manifest())
    ledger.close()


def test_settlement_uses_frozen_request_price_and_reconciliation_model(tmp_path):
    ledger = amended(tmp_path)
    request(ledger, 'plus', 'p')
    ledger.register_run('max', manifest(MAX, 'continuation', selection()))
    ledger.reserve('unknown-max', 'max', 'R', 'ada', 'h', Reservation(61440, 8202, 1032552))
    with pytest.raises(ValueError, match='settlement_tariff_mismatch'):
        ledger.settle('unknown-max', {'input_tokens': 100, 'output_tokens': 100}, 1000, '{}')
    ledger.unknown('unknown-max', 'timeout_unknown')
    evidence = {'provider': 'aliyun_bailian', 'provider_request_id': 'billing-id',
                'model_id': PLUS, 'record_sha256': 'c'*64, 'reference': 'local export',
                'verified_by': 'test operator', 'verified_at': '2026-10-20T00:00:00Z', 'disposition': 'billed'}
    with pytest.raises(ValueError, match='reconciliation_evidence_required'):
        ledger.reconcile('unknown-max', {'input_tokens': 100, 'output_tokens': 100}, 4800, evidence)
    evidence['model_id'] = MAX
    ledger.reconcile('unknown-max', {'input_tokens': 100, 'output_tokens': 100}, 4800, evidence)
    assert ledger.request('unknown-max')['status'] == 'RECONCILED'
    assert ledger.usage()[3] == BASELINE['occupied_cost_micros'] + 1000 + 4800
    ledger.close()


@pytest.mark.parametrize('model_id', [PLUS, MAX])
def test_current_model_format_repair_replays_without_new_spend(tmp_path, monkeypatch, model_id):
    from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
    ledger = amended(tmp_path)
    run = 'plus'
    if model_id == MAX:
        request(ledger, 'plus', 'qualification')
        ledger.register_run('max', manifest(MAX, 'continuation', selection()))
        run = 'max'
    monkeypatch.setenv('DASHSCOPE_BASE_URL', 'https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'FAKE-TEST-ONLY')
    class Transport:
        calls = 0
        def post(self, cfg, payload):
            self.calls += 1
            action = {'tool': 'discover_sources', 'parameters': {}}
            if self.calls == 2: action.update(reason='Read permitted catalog', evidence_ids=[])
            return {'model': cfg.model_id, 'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(action)}}],
                    'usage': {'prompt_tokens': 100, 'completion_tokens': 100}}
    transport = Transport()
    model = StageAccountedModel(ReadinessModel(cloud_config(model_id), transport), ledger, run, lambda: None)
    context = {'role': 'ada', 'specification': {}, 'documents': {}, 'observations': [], 'state': {}}
    response, usage = model.propose(context, 'proposal', 'R')
    assert usage['format_repair']['repair_request_id'] == 'proposal:format:1'
    total = ledger.usage()
    ledger.close(); ledger = StageLedger(tmp_path, PLAN)
    model = StageAccountedModel(ReadinessModel(cloud_config(model_id), transport), ledger, run, lambda: None)
    assert model.propose(context, 'proposal', 'R')[0] == response
    assert transport.calls == 2 and ledger.usage() == total
    assert ledger.db.execute('SELECT count(*) FROM request_pricing WHERE request_id LIKE ?', ('proposal%',)).fetchone()[0] == 2
    ledger.close()


def test_historical_reconciliation_cannot_enlarge_plus_window(tmp_path):
    ledger = amended(tmp_path)
    evidence = {'provider': 'aliyun_bailian', 'provider_request_id': 'not-billed',
                'model_id': PLUS, 'record_sha256': 'c'*64, 'reference': 'local export',
                'verified_by': 'test operator', 'verified_at': '2026-10-20T00:00:00Z', 'disposition': 'not_billed'}
    ledger.reconcile('old-0', {'input_tokens': 0, 'output_tokens': 0}, 0, evidence)
    for n in range(10): request(ledger, 'plus', f'p-{n}', full=True)
    with pytest.raises(ValueError, match='budget_window_exhausted'):
        request(ledger, 'plus', 'eleventh')
    ledger.close()


def historical_replay_case(tmp_path, monkeypatch):
    from ada.adapters.catalog import digest
    from ada.adapters.readiness_model import ReadinessModel
    monkeypatch.setenv('DASHSCOPE_BASE_URL', 'https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1')
    cfg = replace(cloud_config(), version=PLAN_V21['version'])
    context = {'role': 'ada', 'specification': {'title': 'Historical task'},
               'documents': {}, 'observations': [], 'state': {}}
    ledger = history(tmp_path)
    # Give one historical fixture the exact original immutable model/payload.
    original_manifest = {'plan': PLAN_V21, 'model_config': asdict(cfg)}
    ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',
                      (json.dumps(original_manifest), 'old-run-2'))
    payload = ReadinessModel(cfg, None).project(context)
    ledger.db.execute('UPDATE requests SET projection=? WHERE id=?', (digest(payload), 'old-2'))
    ledger.amend_plan(PLAN, AUTHORIZATION)
    return ledger, cfg, context


def test_historical_settled_replay_after_upgrade_requires_exact_original_identity(tmp_path, monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
    ledger, cfg, context = historical_replay_case(tmp_path, monkeypatch)
    class NeverSend:
        def post(self, *_): pytest.fail('Historical replay reached transport')
    def no_authority_call(): pytest.fail('Historical replay attempted new request authorization')
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    model = StageAccountedModel(ReadinessModel(cfg, NeverSend()), ledger, 'old-run-2', no_authority_call)
    before = ledger.usage()
    response, usage = model.propose(context, 'old-2', 'R')
    assert response == '{}' and usage['replayed'] is True
    assert ledger.usage() == before
    assert ledger.db.execute('SELECT count(*) FROM request_pricing').fetchone()[0] == 0
    changed = copy.deepcopy(context); changed['specification']['title'] = 'Changed historical task'
    with pytest.raises(ValueError, match='request_identity_changed'):
        model.propose(changed, 'old-2', 'R')
    with pytest.raises(ValueError, match='request_identity_changed'):
        model.propose(context, 'old-2', 'different-requirement')
    with pytest.raises(ValueError, match='v23_new_request_requires_current_run'):
        model.propose(context, 'new-historical-request', 'R')
    with pytest.raises(ValueError, match='v23_new_request_requires_current_run'):
        model.propose(context, 'old-3', 'R')  # Different registered run.
    for changed_cfg in [replace(cfg, model_id=MAX), replace(cfg, temperature=.5),
                        replace(cfg, input_price_micros_per_million=1),
                        replace(cfg, max_input_tokens=61441)]:
        changed_model = StageAccountedModel(ReadinessModel(changed_cfg, NeverSend()), ledger, 'old-run-2', no_authority_call)
        with pytest.raises(ValueError, match='request_model_config_changed'):
            changed_model.propose(context, 'old-2', 'R')
    ledger.db.execute("UPDATE requests SET role='planning_owner' WHERE id='old-2'")
    with pytest.raises(ValueError, match='request_identity_changed'):
        model.propose(context, 'old-2', 'R')
    ledger.db.execute("UPDATE requests SET role='ada',reserve_cost=reserve_cost+1 WHERE id='old-2'")
    with pytest.raises(ValueError, match='request_identity_changed'):
        model.propose(context, 'old-2', 'R')
    ledger.close()


@pytest.mark.parametrize('status,error', [('UNKNOWN','request_billing_unknown'),
                                         ('PENDING','request_billing_unknown'),
                                         ('RECONCILED','request_reconciled_without_response')])
def test_historical_nonsettled_rows_never_become_replay(tmp_path, monkeypatch, status, error):
    ledger, cfg, _ = historical_replay_case(tmp_path, monkeypatch)
    ledger.db.execute('UPDATE requests SET status=? WHERE id=?', (status, 'old-2'))
    with pytest.raises(ValueError, match=error):
        ledger.validate_model('old-run-2', asdict(cfg), 'old-2')
    ledger.close()


def test_historical_replay_without_original_config_fails_closed(tmp_path, monkeypatch):
    ledger, cfg, _ = historical_replay_case(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='historical_model_config_missing'):
        ledger.validate_model('old-run-3', asdict(cfg), 'old-3')
    ledger.close()
