"""Offline entry tests: synthetic temporary history only; no real authority."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada import cli_gate_a_priority as entry
from ada.state import priority_delivery_budget as policy
from ada.state import priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadinessStore
from scripts.build_requirement_knowledge import build_from_source
from testbed.manufacturing.prepare import prepare as prepare_environment
from tests.unit.test_priority_delivery_runtime import seeded, activate_fixture


def forbidden(*args, **kwargs):
    raise AssertionError('unexpected writer, secret access or transport')


@pytest.fixture
def frozen(seeded, tmp_path, monkeypatch):
    ledger, snapshot, _ = seeded
    root = Path(entry.__file__).resolve().parents[2]
    for relative in entry.COVERAGE_ADMISSION['evidence_sha256']:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / relative).read_bytes())
    environment = tmp_path / 'environment'
    prepare_environment(environment)
    original = CatalogSource(environment)
    # Software-only environment; the live production constant remains unchanged.
    import ada.cli_gate_a as cli
    monkeypatch.setattr(cli, 'APPROVED_ENVIRONMENT', original.version)
    monkeypatch.setattr(cli, 'APPROVED_COMPONENTS', {
        k: digest(getattr(original, k)) for k in ('specification', 'rules', 'conditions')})
    source = entry.Source(environment)
    knowledge = tmp_path / 'knowledge'
    build_from_source(source, knowledge, 'gate-a-synthetic')
    grants = json.loads((knowledge / 'grants.json').read_bytes())
    for item in grants['documents'].values():
        item['cloud_roles'] = ['ada']
    (knowledge / 'grants.json').write_bytes(canonical(grants))

    def build(unit):
        return SimpleNamespace(source=source, knowledge=None, manifest={'interface_only': True},
            envelope={'role': 'ada', 'state': {'unit': unit}},
            check=lambda action, envelope: {'validator_version': 'test-only', 'checks': ['schema'], 'errors': []})
    module = SimpleNamespace(UNITS=policy.COMPATIBILITY, build=build,
                             configure_adapter=lambda adapter, unit: None)
    monkeypatch.setattr(entry, 'interface_module', lambda: module)
    monkeypatch.setattr(entry, 'implementation', lambda root: {'test-only': 'a' * 64})
    path = tmp_path / 'freeze.json'
    result = entry.prepare(tmp_path, ledger.directory, path, environment=environment,
        corpus=knowledge / 'corpus.json', grants=knowledge / 'grants.json', enterprise='gate-a-synthetic')
    return ledger, path, result, source


def test_prepare_preflight_are_readonly_and_honest(frozen, monkeypatch, tmp_path):
    ledger, path, result, _ = frozen
    before = list(ledger.db.iterdump())
    monkeypatch.setattr(entry, 'StageLedger', forbidden)
    monkeypatch.setattr(entry, 'HTTPSJSONTransport', forbidden)
    monkeypatch.setattr(entry, 'ReadinessStore', forbidden)
    value = entry.preflight(tmp_path, ledger.directory, path)
    assert result['status'] == 'PREPARED_NOT_ADMITTED'
    assert value['paid_enabled'] is False and value['gate_a_pass'] is False
    assert value['model_api_calls'] == 0
    assert set(value['blockers']) == {'priority_paid_window_not_authorized',
        'priority_qualification_materials_missing'}
    frozen_value = json.loads(path.read_bytes())
    assert frozen_value['coverage_admission'] == entry.coverage_admission(tmp_path)
    assert frozen_value['coverage_admission']['actual_requirement_coverage_accepted'] is False
    assert frozen_value['coverage_admission']['main_identity_repair_required'] is True
    assert list(ledger.db.iterdump()) == before
    assert not (ledger.directory / 'sender.lock').exists()


@pytest.mark.parametrize('unit', policy.UNITS)
@pytest.mark.parametrize('execute', [False, True])
def test_all_execution_denied_before_writer_or_transport(tmp_path, monkeypatch, unit, execute):
    monkeypatch.setattr(runtime, 'AUTHORIZATION', None)
    assert runtime.AUTHORIZATION is None
    monkeypatch.setattr(entry, 'StageLedger', forbidden)
    monkeypatch.setattr(entry, 'ReadOnlyLedger', forbidden)
    monkeypatch.setattr(entry, 'HTTPSJSONTransport', forbidden)
    monkeypatch.setattr(entry, 'ReadinessStore', forbidden)
    monkeypatch.setattr(entry, 'load_freeze', forbidden)
    with pytest.raises(PermissionError, match='not_authorized' if execute else 'explicit_execute'):
        entry.execute_unit(tmp_path, tmp_path, tmp_path / 'unread.json', tmp_path / 'runs', unit, execute=execute)
    assert not (tmp_path / 'runs').exists()


def test_freeze_cannot_supply_authority_or_coverage(frozen, tmp_path):
    ledger, path, _, _ = frozen
    value = json.loads(path.read_bytes())
    value['coverage_admission'] = {'decision': 'PASS'}
    value['authorization'] = {'approved': True}
    path.write_bytes(canonical(value))
    with pytest.raises(ValueError, match='freeze_changed'):
        entry.preflight(tmp_path, ledger.directory, path)
    with pytest.raises(PermissionError, match='not_authorized'):
        entry.execute_unit(tmp_path, ledger.directory, path, tmp_path / 'runs', policy.FULL, execute=True)


@pytest.mark.parametrize('relative', entry.COVERAGE_ADMISSION['evidence_sha256'])
def test_coverage_evidence_changes_revoke_frozen_admission(frozen, tmp_path, relative):
    ledger, path, _, _ = frozen
    before = list(ledger.db.iterdump())
    evidence = tmp_path / relative
    evidence.write_bytes(evidence.read_bytes() + b'\nchanged\n')
    with pytest.raises(ValueError, match='coverage_evidence_changed'):
        entry.preflight(tmp_path, ledger.directory, path)
    assert list(ledger.db.iterdump()) == before


@pytest.mark.parametrize('field,value', [
    ('version', 'different'), ('main_identity_repair_required', False),
    ('validation_missing_is_data_blocker', True), ('actual_requirement_coverage_accepted', True),
    ('business_result_accepted', True), ('paid_authority', True), ('runtime_reviews_required', []),
])
def test_frozen_capability_cannot_relax_runtime_acceptance(frozen, tmp_path, field, value):
    ledger, path, _, _ = frozen
    freeze = json.loads(path.read_bytes())
    freeze['coverage_admission'][field] = value
    path.write_bytes(canonical(freeze))
    with pytest.raises(ValueError, match='freeze_changed'):
        entry.preflight(tmp_path, ledger.directory, path)


def test_coverage_admission_is_detached_host_metadata_not_model_material(frozen, tmp_path):
    ledger, path, _, _ = frozen
    approved = entry.coverage_admission(tmp_path)
    approved['runtime_reviews_required'].clear()
    assert entry.coverage_admission(tmp_path)['runtime_reviews_required']
    freeze = json.loads(path.read_bytes())
    source, knowledge, case = entry.materials(freeze, policy.COMPATIBILITY[0])
    manifest = entry.manifest_for(ledger, freeze, policy.COMPATIBILITY[0], source, knowledge, case)
    body = json.dumps({'manifest': manifest, 'envelope': case.envelope})
    assert 'coverage_admission' not in body
    assert 'priority-offline-coverage-admission-v1' not in body
    assert 'gate_a_acceptance_capability_audit' not in body
    assert runtime.AUTHORIZATION is None


def test_changed_original_ledger_blocks_before_new_window(frozen, tmp_path):
    ledger, path, _, _ = frozen
    ledger.db.execute("UPDATE requests SET error='different' WHERE id='old-0'")
    with pytest.raises(ValueError, match='original_ledger_changed'):
        entry.preflight(tmp_path, ledger.directory, path)


def test_changed_knowledge_revokes_frozen_material(frozen, tmp_path):
    ledger, path, _, _ = frozen
    freeze = json.loads(path.read_bytes())
    Path(freeze['knowledge']['grants']).write_text('{}')
    with pytest.raises(ValueError, match='knowledge_changed'):
        entry.preflight(tmp_path, ledger.directory, path)


def test_fresh_environment_is_not_approved_by_its_own_manifest(tmp_path):
    prepare_environment(tmp_path / 'fresh')
    with pytest.raises(ValueError, match='environment_not_approved'):
        entry.Source(tmp_path / 'fresh')


def test_source_copies_literal_rules_and_never_modifies_source(frozen):
    _, _, _, source = frozen
    before = source.original._read('specification.json')
    assert source.specification['confirmed_business_reference'] == source.original.rules
    assert source.discover()['source_version'] == source.version
    assert source.original._read('specification.json') == before
    source.specification['confirmed_business_reference']['unexpected'] = True
    with pytest.raises(ValueError, match='source_changed'):
        source.check_unchanged()


def test_qualification_strict_normal_input_and_no_data_tools(frozen, tmp_path):
    _, _, _, source = frozen
    case = {'version': 'normal-case-v1', 'classification': 'synthetic_business_input',
        'case_id': 'new-qualification', 'base_source_version': source.original.version,
        'clauses': source.specification['clauses'][:2], 'rules': source.rules}
    path = tmp_path / 'case.json'; path.write_bytes(canonical(case))
    candidate = entry.Source(source.original.root, path)
    assert [x['id'] for x in candidate.specification['clauses']] == ['S1', 'S2']
    with pytest.raises(ValueError, match='record_investigation_forbidden'):
        candidate.discover()
    case['scoring_answers'] = []
    path.write_bytes(canonical(case))
    with pytest.raises(ValueError, match='input_contract'):
        entry.Source(source.original.root, path)


def test_host_bindings_recreated_from_frozen_material_after_reopen(frozen, seeded, tmp_path):
    ledger, path, _, _ = frozen
    activate_fixture(seeded)
    freeze = json.loads(path.read_bytes())
    source, knowledge, case = entry.materials(freeze, policy.COMPATIBILITY[0])
    runs = tmp_path / 'runs'; store = ReadinessStore(runs)
    run_id = store.run_id
    manifest = entry.manifest_for(ledger, freeze, policy.COMPATIBILITY[0], source, knowledge, case)
    ledger.register_run(run_id, manifest)
    store.close()
    # A new readonly ledger has none of the first process's callbacks or stores.
    reopened = entry.ReadOnlyLedger(ledger.directory)
    before = list(ledger.db.iterdump())
    contexts = entry.rebind_runs(reopened, freeze, runs, transport=SimpleNamespace(post=forbidden))
    try:
        ctx = contexts[policy.COMPATIBILITY[0]]
        assert ctx['store'].run_id == run_id
        assert ctx['model'].ledger is reopened
        assert reopened._priority_run_stores[run_id] is ctx['store']
        assert reopened._priority_admission_contexts[run_id]['interface_check'] is ctx['case'].check
        assert list(ledger.db.iterdump()) == before
    finally:
        for ctx in contexts.values():
            ctx['store'].close()
        reopened.close()


def test_stale_registered_manifest_rejected_during_rebind(frozen, seeded, tmp_path):
    ledger, path, _, _ = frozen
    activate_fixture(seeded)
    freeze = json.loads(path.read_bytes())
    source, knowledge, case = entry.materials(freeze, policy.COMPATIBILITY[0])
    runs = tmp_path / 'runs'; store = ReadinessStore(runs)
    manifest = entry.manifest_for(ledger, freeze, policy.COMPATIBILITY[0], source, knowledge, case)
    ledger.register_run(store.run_id, manifest)
    store.save({'manifest': dict(manifest, priority_workflow_freeze='0' * 64)})
    store.close()
    with pytest.raises(ValueError, match='checkpoint_manifest_changed'):
        entry.rebind_runs(ledger, freeze, runs, transport=SimpleNamespace(post=forbidden))


def test_dispatch_uses_priority_entry(monkeypatch):
    from ada.cli_gate_a import main
    monkeypatch.setattr(entry, 'main', lambda argv: {'called': argv})
    assert main(['priority', 'preflight', '--freeze', 'f.json']) == {'called': ['preflight', '--freeze', 'f.json']}


@pytest.mark.parametrize('operation', ['prepare', 'preflight'])
def test_console_success_does_not_turn_json_result_into_error_exit(operation, monkeypatch, capsys, tmp_path):
    """The installed console wrapper uses sys.exit(ada.cli.main())."""
    from ada import cli
    import ada.cli_gate_a as gate_cli
    result = {'status': 'PREPARED_NOT_ADMITTED', 'paid_enabled': False,
              'gate_a_pass': False, 'model_api_calls': 0}
    monkeypatch.setattr(gate_cli, 'project_root', lambda: tmp_path)
    monkeypatch.setattr(gate_cli, 'shared_stage', lambda root: tmp_path / 'unused-stage')
    monkeypatch.setattr(entry, operation, lambda *args, **kwargs: result)
    argv = ['ada', 'gate-a', 'priority', operation, '--freeze', str(tmp_path / 'unused.json')]
    if operation == 'prepare':
        argv += ['--environment', 'unused-environment', '--corpus', 'unused-corpus',
                 '--grants', 'unused-grants', '--enterprise', 'software-test']
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(SystemExit) as stopped:
        sys.exit(cli.main())
    assert stopped.value.code in (None, 0)
    captured = capsys.readouterr()
    assert json.loads(captured.out) == result
    assert captured.err == ''
    assert not (tmp_path / 'unused-stage').exists()


def test_all_real_interface_bindings_survive_fresh_process_objects(frozen, seeded, tmp_path, monkeypatch):
    from scripts import priority_interface_preflight as probe
    from tests.integration.test_priority_interface_preflight import action_for
    from ada.state import priority_admission as admission
    ledger, path, _, _ = frozen
    activate_fixture(seeded)
    monkeypatch.setattr(entry, 'interface_module', lambda: probe)
    freeze = json.loads(path.read_bytes())
    freeze['interfaces'] = {u: digest(entry.interface_material(probe.build(u))) for u in probe.UNITS}
    runs = tmp_path / 'real-interface-runs'
    class Transport:
        calls = 0
        ctx = None
        def post(self, cfg, payload):
            self.calls += 1
            unit = self.ctx['manifest']['budget_window']
            adapter = self.ctx['model'].model
            binding = adapter._thin_bindings[adapter._thin_request_id]
            wire = probe._wire(action_for(unit), binding)
            return {'model': cfg.model_id, 'usage': {'prompt_tokens': 100, 'completion_tokens': 50},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(wire)}}]}
    transport = Transport()
    stores = []
    for unit in probe.UNITS:
        source, knowledge, case = entry.materials(freeze, unit)
        manifest = entry.manifest_for(ledger, freeze, unit, source, knowledge, case)
        store = ReadinessStore(runs)
        stores.append(store)
        ledger.register_run(store.run_id, manifest)
        ctx = entry.bind_context(ledger, freeze, store, unit, transport=transport)
        transport.ctx = ctx
        cfg = ctx['model'].model.config
        monkeypatch.setenv(cfg.credential_ref[4:], 'FAKE-TEST-ONLY')
        role = 'owner' if case.envelope['role'] == 'planning_owner' else 'ada'
        ctx['model'].propose(case.envelope, f'{store.run_id}:{role}:0', 'priority-interface')
        admission.record_interface_check(ledger, store.run_id, case.envelope)
    for store in stores:
        store.close()
    before = list(ledger.db.iterdump())
    reopened = entry.ReadOnlyLedger(ledger.directory)
    contexts = entry.rebind_runs(reopened, freeze, runs, transport=SimpleNamespace(post=forbidden))
    try:
        packet = admission.interface_packet(reopened)
        assert {row['unit'] for row in packet['items']} == set(probe.UNITS)
        assert transport.calls == 7
        assert list(ledger.db.iterdump()) == before
    finally:
        for ctx in contexts.values():
            ctx['store'].close()
        reopened.close()
