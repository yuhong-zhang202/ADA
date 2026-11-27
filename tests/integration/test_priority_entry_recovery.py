"""CLI host handoff against the real recovery registry and Graph; no model API."""
import json
from hashlib import sha256
from types import SimpleNamespace

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.agent.readiness import run
from ada.state import priority_delivery_budget as policy
from ada.state import readiness_recovery as recovery
from ada.state.readiness_store import ReadinessStore
from ada.state.readiness_review import registered_acceptance_review
from tests.integration.test_gate_a_recovery import waiting, acceptance
from tests.integration.test_gate_a_delivery import case, pause, register
import pytest


def test_priority_recovery_export_registration_reopen_and_same_run_resume(waiting, tmp_path):
    source, runner, tools, store, model, manifest = waiting
    run_id = store.run_id; runs = store.directory.parent
    context = {'source': source, 'store': store, 'knowledge': None,
               'model': SimpleNamespace(original_request_reader=None), 'manifest': manifest}
    contexts = {policy.FULL: context}
    output = tmp_path / 'recovery-review-packet.json'
    entry.review(None, contexts, 'recovery', 'export', output=output)
    packet = json.loads(output.read_bytes())
    assert packet == recovery.packet(source, store.load())
    task_id = 'explicit-software-review-not-business-acceptance'
    entry.review(None, contexts, 'recovery', 'begin', task_id=task_id)
    uncertainty = packet['proposal']['parameters']['unresolved'][0]
    ref = next(e['id'] for e in packet['evidence'] if e['tool'] == 'inspect_source')
    record = {'task_id': task_id, 'candidate_sha256': digest(packet),
        'reviewer_kind': 'independent_recovery_review', 'decision': 'ALLOW_LOCAL_REPAIR',
        'definitions_complete': True, 'findings': [], 'repair_requirement_ids': ['R1'],
        'dispositions': [{'uncertainty': uncertainty, 'requirement_ids': ['R3'], 'status': 'UNVERIFIED',
            'cause': 'validation_missing', 'evidence_ids': [ref], 'alternatives_exhausted': False,
            'reason': 'Explicit software review fixture; no business claim.', 'deferral_event_id': None}],
        'noninterference': [{'uncertainty': uncertainty, 'does_not_affect_repair': True,
            'evidence_ids': [ref], 'reason': 'Explicit software independence fixture.'}]}
    report = tmp_path / 'recovery-report.json'; report.write_text(json.dumps(record))
    # Lose every in-process journal binding before recording the returned report.
    store.close()
    rebuilt = ReadinessStore(runs, run_id)
    context['store'] = rebuilt
    try:
        entry.review(None, contexts, 'recovery', 'complete', task_id=task_id, report=report,
                     report_sha256=sha256(report.read_bytes()).hexdigest())
        receipt = recovery.registered(source, rebuilt.load(), rebuilt)
        assert receipt['requirement_statuses'] == {'R3': 'UNVERIFIED'}
        result = run(source, model, tools, rebuilt, manifest, offline_owner=True,
                     acceptance_review=registered_acceptance_review)
        assert result['stop_reason'] == 'WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
        assert runner.calls == 0 and rebuilt.run_id == run_id
        acceptance(source, rebuilt)
        result = run(source, model, tools, rebuilt, manifest, offline_owner=True,
                     acceptance_review=registered_acceptance_review)
        assert result['stop_reason'] == 'PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED'
        assert result['requirements'][0]['outcome'] == 'FIXED'
        assert next(r for r in result['requirements'] if r['id'] == 'R3')['outcome'] == 'INCOMPLETE'
        assert result['deep_scope_ready'] is False and rebuilt.run_id == run_id
    finally:
        rebuilt.close()
        # The fixture owns the original handle and closes it on teardown.
        store.close = lambda: None


@pytest.mark.parametrize('decision', [None, 'PASS', 'NOT_MET'])
def test_selection_cli_resumes_registered_local_acceptance_without_key(tmp_path, monkeypatch, decision):
    """Actual registry, checkpoint, graph and artifacts; sandbox/reviewer are software doubles."""
    from contextlib import contextmanager
    from ada import cli_gate_a
    from ada.state import priority_delivery_runtime as runtime
    from tests.integration.test_gate_a_route import setup
    from tests.integration.test_independent_review_checkpoint import register_offline_review

    source, runner, tools, store, model = setup(tmp_path)
    manifest = {'independent_acceptance_required': True, 'execute_approved_plan': True}
    run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert store.load()['stop_reason'] == 'WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
    if decision is not None:
        register_offline_review(source,store,decision=decision)
    assert not store.load().get('acceptance_plan')
    calls = model.calls
    run_id = store.run_id
    runs = store.directory.parent
    store.close()
    reopened = ReadinessStore(runs,run_id)
    context = {'store': reopened, 'source': source, 'knowledge': None,
               'model': model, 'manifest': manifest, 'case': None}
    @contextmanager
    def session(*args, **kwargs):
        yield SimpleNamespace(usage=lambda: ()), {'selection_successor': {}}, {policy.FULL: context}
    monkeypatch.setattr(entry,'session',session)
    monkeypatch.setattr(runtime,'_authorized',lambda: None)
    monkeypatch.delenv(entry.configuration(policy.FULL).credential_ref[4:],raising=False)
    monkeypatch.setattr(cli_gate_a,'git',lambda *args: '')
    monkeypatch.setattr(cli_gate_a,'runner',lambda directory: runner)
    monkeypatch.setattr(entry,'ReadinessTools',lambda *args,**kwargs: tools)
    try:
        result = entry.execute_unit(tmp_path,tmp_path,tmp_path,runs,policy.FULL,execute=True,resume=True)
        assert result['run_id'] == run_id and model.calls == calls
        assert runner.calls == (1 if decision == 'PASS' else 0)
        assert result['stop_reason'] == ('REQUIREMENT_ACCEPTANCE_COMPLETE' if decision == 'PASS'
                                         else 'WAITING_INDEPENDENT_ACCEPTANCE_REVIEW')
    finally:
        reopened.close()


@pytest.mark.parametrize('decision', ['UNFROZEN', None, 'NOT_MET', 'PASS'])
def test_cli_requirement_review_resume_only_requires_key_after_pass(case, monkeypatch, decision):
    from contextlib import contextmanager
    from ada import cli_gate_a
    from ada.state import gate_a_delivery as delivery
    from ada.state import priority_delivery_runtime as runtime

    if decision == 'UNFROZEN':
        def interrupted(*args, **kwargs):
            raise RuntimeError('interrupted-before-freeze')
        with monkeypatch.context() as patch:
            patch.setattr(delivery,'advance',interrupted)
            with pytest.raises(RuntimeError,match='interrupted-before-freeze'):
                run(case.source,case.model,case.tools,case.store,case.manifest)
        assert case.store.load()['phase'] == delivery.PHASE
        assert not case.store.load().get('delivery_snapshot')
    else:
        pause(case)
        if decision:
            register(case,decision=decision)
    calls = len(case.model.calls)
    run_id = case.store.run_id
    runs = case.store.directory.parent
    case.store.close();case.store = ReadinessStore(runs,run_id)
    before = case.store.load(); events = case.store.events()
    context = {'store':case.store,'source':case.source,'knowledge':case.knowledge,
               'model':case.model,'manifest':case.manifest,'case':None}
    @contextmanager
    def session(*args, **kwargs):
        yield SimpleNamespace(usage=lambda: ()), {'selection_successor': {}}, {policy.FULL:context}
    monkeypatch.setattr(entry,'session',session)
    monkeypatch.setattr(runtime,'_authorized',lambda: None)
    monkeypatch.delenv(entry.configuration(policy.FULL).credential_ref[4:],raising=False)
    monkeypatch.setattr(cli_gate_a,'git',lambda *args: '')
    monkeypatch.setattr(cli_gate_a,'runner',lambda directory: None)
    if decision == 'PASS':
        with pytest.raises(PermissionError,match='credential_unavailable'):
            entry.execute_unit(case.root,case.root,case.root,runs,policy.FULL,execute=True,resume=True)
        assert case.store.load() == before and case.store.events() == events
    else:
        result = entry.execute_unit(case.root,case.root,case.root,runs,policy.FULL,execute=True,resume=True)
        assert result['stop_reason'] == delivery.WAITING
        assert case.store.load()['delivery_snapshot']
        delivery.review_packet(case.source,case.store,case.knowledge,case.model.original_request_reader)
    assert len(case.model.calls) == calls


@pytest.mark.parametrize('decision', [None, 'NOT_MET', 'ALLOW_LOCAL_REPAIR'])
def test_cli_waiting_recovery_review_without_key(waiting, tmp_path, monkeypatch, decision):
    from contextlib import contextmanager
    from ada import cli_gate_a
    from ada.state import priority_delivery_runtime as runtime
    from tests.integration.test_gate_a_recovery import review_record, register as register_recovery
    source, runner, tools, store, model, manifest = waiting
    if decision:
        record = review_record(source,store)
        record['decision'] = decision
        register_recovery(source,store,record)
    calls = model.calls
    run_id = store.run_id; runs = store.directory.parent
    store.close(); reopened = ReadinessStore(runs,run_id)
    before = reopened.load(); events = reopened.events()
    ctx = {'store':reopened,'source':source,'knowledge':None,'model':model,'manifest':manifest,'case':None}
    @contextmanager
    def session(*args, **kwargs):
        yield SimpleNamespace(usage=lambda: ()), {'selection_successor': {}}, {policy.FULL:ctx}
    monkeypatch.setattr(entry,'session',session)
    monkeypatch.setattr(runtime,'_authorized',lambda: None)
    monkeypatch.delenv(entry.configuration(policy.FULL).credential_ref[4:],raising=False)
    monkeypatch.setattr(cli_gate_a,'git',lambda *args: '')
    monkeypatch.setattr(cli_gate_a,'runner',lambda directory: runner)
    monkeypatch.setattr(entry,'ReadinessTools',lambda *args,**kwargs: tools)
    try:
        if decision == 'ALLOW_LOCAL_REPAIR':
            with pytest.raises(PermissionError,match='credential_unavailable'):
                entry.execute_unit(tmp_path,tmp_path,tmp_path,runs,policy.FULL,execute=True,resume=True)
            assert reopened.load() == before and reopened.events() == events
        else:
            result = entry.execute_unit(tmp_path,tmp_path,tmp_path,runs,policy.FULL,execute=True,resume=True)
            assert result['stop_reason'] == recovery.WAITING
        assert model.calls == calls and runner.calls == 0
    finally:
        reopened.close()
        store.close = lambda: None


@pytest.mark.parametrize('changed_artifact', [False, True])
def test_source_edges_key_free_report_recovery_revalidates_actual_artifact(tmp_path, monkeypatch, changed_artifact):
    from contextlib import contextmanager
    from pathlib import Path
    from ada import cli_gate_a
    from ada.state import priority_delivery_runtime as runtime
    from tests.integration.test_gate_a_route import setup
    from tests.integration.test_independent_review_checkpoint import register_offline_review
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    register_offline_review(source,store,decision='PASS')
    run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    checkpoint=store.load();assert checkpoint['acceptance']['formal_outcome']=='PASS'
    checkpoint.update(done=False,phase='reporting');store.save(checkpoint)
    if changed_artifact:Path(checkpoint['artifact']['view_path']).write_text('changed software artifact')
    calls=model.calls;runner_calls=runner.calls
    with pytest.raises(ValueError,match='source_edges_paid_resume_stopped'):
        entry.require_source_edges_paid_resume(checkpoint,store.events())
    monkeypatch.delenv(entry.configuration(policy.FULL).credential_ref[4:],raising=False)
    context={'store':store,'source':source,'knowledge':None,'model':model,'manifest':manifest,'case':None}
    @contextmanager
    def session(*args,**kwargs):
        entry.require_source_edges_paid_resume(store.load(),store.events(),allow_local_report=True)
        yield SimpleNamespace(usage=lambda:()),{'selection_successor':{},'source_edges_successor':{}},{policy.FULL:context}
    monkeypatch.setattr(entry,'session',session);monkeypatch.setattr(runtime,'_authorized',lambda:None)
    monkeypatch.setattr(cli_gate_a,'git',lambda *args:'');monkeypatch.setattr(cli_gate_a,'runner',lambda directory:runner)
    monkeypatch.setattr(entry,'ReadinessTools',lambda *args,**kwargs:tools)
    try:
        result=entry.execute_unit(tmp_path,tmp_path,tmp_path,store.directory.parent,policy.FULL,execute=True,resume=True)
        assert (store.directory/'report.json').is_file() and model.calls==calls and runner.calls==runner_calls
        assert result['stop_reason']==('SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED' if changed_artifact else 'REQUIREMENT_ACCEPTANCE_COMPLETE')
    finally:store.close()
