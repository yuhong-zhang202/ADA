"""Finite-window bindings; all model/material examples here are software fixtures."""
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from ada import cli_gate_a_priority as entry
from ada.state import priority_delivery_budget as p, priority_delivery_runtime as r


def test_authority_matches_exact_approved_proposal_and_totals():
    auth = r.SOURCE_EDGES_AUTHORIZATION
    root = Path(r.__file__).resolve().parents[3]
    assert hashlib.sha256((root / auth['proposal_path']).read_bytes()).hexdigest() == auth['proposal_sha256']
    assert (auth['max_stage_requests'], auth['max_stage_runs'], auth['max_stage_cost_micros']) == (470, 64, 41000000)
    assert (auth['max_new_requests'], auth['max_new_runs'], auth['extra_restarts'], auth['transport_retries']) == (46, 2, 0, 0)
    policy = {'reference_successor': p.REFERENCE_SUCCESSOR, 'staging_successor': p.STAGING_SUCCESSOR,
              'selection_successor': p.SELECTION_SUCCESSOR, 'source_edges_successor': p.SOURCE_EDGES_SUCCESSOR}
    caps = [cap for unit in (p.QUALIFICATION, p.FULL)
            for cap in (*p._schedule(unit, policy), p.correction_cap(policy))]
    assert len(caps) == 46 and sum(caps) == 6500000
    assert r.SOURCE_EDGES_BASELINE['occupied_micros'] + sum(p.amount(c)['cost_micros'] for c in caps) == 40822016
    assert r.SOURCE_EDGES_BASELINE['input_tokens'] + sum(caps) == auth['max_stage_input_tokens']
    assert r.SOURCE_EDGES_BASELINE['output_tokens'] + len(caps)*p.OUTPUT == auth['max_stage_output_tokens']


def test_empty_new_authority_rejected_before_database_access():
    with pytest.raises(PermissionError, match='source_edges_successor_authorization_changed'):
        r._amend_source_edges_successor(None, {}, None)


def test_previous_launch_review_cannot_authorize_new_window(tmp_path, monkeypatch):
    monkeypatch.setattr(r, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(r, 'SELECTION_LEDGER_PATH', tmp_path/'gate-a-issue30.sqlite')
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {
        'selection_successor': {}, 'source_edges_successor': {}, 'qualification': {}, 'code': {}})
    old = {'version': r.VERSION, 'selection_successor': {'launch_review': {'code_sha256': 'old'}}}
    monkeypatch.setattr(entry, 'ReadOnlyLedger', lambda *args: SimpleNamespace(plan=old, close=lambda: None))
    monkeypatch.setattr(entry, 'StageLedger', lambda *args: pytest.fail('unreviewed new window opened writer'))
    monkeypatch.setenv(entry.configuration(p.QUALIFICATION).credential_ref[4:], 'SOFTWARE_ONLY')
    calls = []
    def missing(root, code, *, source_edges=False, freeze=None):
        calls.append(source_edges)
        raise PermissionError('new_window_review_required')
    monkeypatch.setattr(entry, 'require_selection_review', missing)
    with pytest.raises(PermissionError, match='new_window_review_required'):
        with entry.session(tmp_path, tmp_path, tmp_path, tmp_path, execute=True, mutate=True,
                           run_unit=p.QUALIFICATION):
            pytest.fail('new window opened')
    assert calls == [True]


@pytest.mark.parametrize('field', ['relation_representation', 'normal_source_review', 'relation_reasoning'])
@pytest.mark.parametrize('value', [None, False, 'shared-context-selections-v2'])
def test_new_run_requires_new_contract_not_old_window(field, value):
    plan = {'source_edges_successor': {'bridge': {'preserved_manifests': {}}},
            'selection_successor': {}, 'representation_successor': {'exists': True},
            'staging_successor': {'exists': True}}
    manifest = {k: p.SOURCE_EDGES_SUCCESSOR[k] for k in
                ('relation_reasoning', 'normal_source_review', 'relation_representation')}
    manifest.update(plan=copy.deepcopy(plan), budget_window=p.QUALIFICATION)
    manifest[field] = value
    with pytest.raises(ValueError, match='source_edges_manifest_changed'):
        r._unit(SimpleNamespace(plan=plan), manifest)


@pytest.fixture
def capacity_bound(tmp_path, monkeypatch):
    import json
    import subprocess
    from ada.adapters.catalog import digest
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    code = {'src/ada/projection.py': 'a'*64}
    knowledge = {'identity': 'k'*64, 'grants_sha256': 'g'*64}
    normal = {'source_version': 's'*64, 'knowledge': knowledge}
    freeze = dict(normal, code=code, qualification=normal)
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: freeze)
    rows = [dict(case='two_clauses_40', phase='relation_plan', variant=str(i), scenario='reachable',
                 admitted=True, input_cap=20000, wire_cap=262144, wire_bytes=20000,
                 conservative_input_tokens=17000, ten_percent_margin=True, runtime_error=None,
                 wire_schema={'status': 'RAN', 'valid': True}) for i in range(861)]
    overlay = {'freeze_sha256': digest(freeze), 'source_version': normal['source_version'],
               'knowledge_identity': knowledge['identity'], 'rubric_or_candidate_loaded': False,
               'normal_input_file_sha256': {'knowledge/grants': knowledge['grants_sha256']}}
    capacity = {'mandatory_route_capacity_status': 'GO_OFFLINE_CAPACITY_ONLY', 'implementation_unchanged': True,
                'relation_representation': 'shared-context-source-edges-v3', 'required_payload_count': 861,
                'model_api_calls': 0, 'implementation_sha256': code,
                'reports': [{'plan_family': 'software', 'anchor_profile': 'software', 'ordinary': rows,
                             'corrections': [], 'cases': [{'case': case, 'normal_input_overlay': copy.deepcopy(overlay)}
                                 for case in ('two_clauses_40', 'eight_clauses_40')]}], 'additional_ordinary': []}
    reference = {'required_results': [dict(row, plan_family='software', anchor_profile='software',
                                         measure_kind='ordinary') for row in rows], 'expected_stop_results': []}
    report = tmp_path/'capacity.json'
    ref = tmp_path/'docs/reports/gate_a_source_edges_qualification_capacity.json'
    ref.parent.mkdir(parents=True);ref.write_text(json.dumps(reference))
    receipt = {'execution_freeze_path': str(tmp_path/'freeze.json'), 'execution_freeze_sha256': digest(freeze),
               'capacity_report_path': str(report)}
    def save(*, pin_reviewed=True):
        report.write_text(json.dumps(capacity))
        if pin_reviewed:
            (tmp_path/'docs/reports/gate_a_source_edges_window_wiring.json').write_text(json.dumps(
                {'final_paid_grants_capacity': {'report_sha256': hashlib.sha256(report.read_bytes()).hexdigest()}}))
        receipt['capacity_report_sha256'] = hashlib.sha256(report.read_bytes()).hexdigest()
        if pin_reviewed:
            subprocess.run(['git', 'add', 'docs/reports'], cwd=tmp_path, check=True)
            receipt['reviewed_target_tree'] = subprocess.check_output(['git', 'write-tree'], cwd=tmp_path, text=True).strip()
    save()
    return code, freeze, capacity, receipt, save


def test_passing_capacity_bound_to_exact_freeze_and_grants(tmp_path, capacity_bound):
    code, freeze, _, receipt, _ = capacity_bound
    entry.require_source_edges_capacity(tmp_path, receipt, code, freeze)
    with pytest.raises(PermissionError, match='launch_capacity_required'):
        entry.require_source_edges_capacity(tmp_path, {}, code, freeze)
    with pytest.raises(PermissionError, match='launch_capacity_required'):
        entry.require_source_edges_capacity(tmp_path, receipt, code, dict(freeze, changed=True))


@pytest.mark.parametrize('changed', ['failed', 'missing_route', 'duplicate_route', 'wrong_freeze',
                                    'wrong_grants', 'old_source_code', 'no_normal_cases', 'raw_report', 'relabel_failure',
                                    'different_fault_path', 'different_fault_code', 'substituted_cap', 'excess_tokens',
                                    'excess_bytes', 'schema_skipped', 'schema_invalid', 'invalid_measurement'])
def test_capacity_mismatch_stops_before_paid_launch(tmp_path, capacity_bound, changed):
    code, freeze, capacity, receipt, save = capacity_bound
    report = capacity['reports'][0]
    if changed == 'failed': report['ordinary'][0]['admitted'] = False
    elif changed == 'missing_route': report['ordinary'].pop()
    elif changed == 'duplicate_route': report['ordinary'][0] = copy.deepcopy(report['ordinary'][1])
    elif changed == 'wrong_freeze': report['cases'][0]['normal_input_overlay']['freeze_sha256'] = 'wrong'
    elif changed == 'wrong_grants': report['cases'][0]['normal_input_overlay']['normal_input_file_sha256']['knowledge/grants'] = 'wrong'
    elif changed == 'old_source_code': capacity['implementation_sha256'] = {'src/ada/projection.py': 'old'}
    elif changed == 'no_normal_cases': report['cases'] = []
    elif changed == 'relabel_failure': report['ordinary'][0].update(admitted=False, expected_contract_stop=True)
    elif changed == 'different_fault_path': report['ordinary'][0]['invalid_reference_path'] = ['basis', 'sources']
    elif changed == 'different_fault_code': report['ordinary'][0]['diagnostic_error_codes'] = ['source_role_key']
    elif changed == 'substituted_cap': report['ordinary'][0].update(input_cap=25000, conservative_input_tokens=20001)
    elif changed == 'excess_tokens': report['ordinary'][0]['conservative_input_tokens'] = 18001
    elif changed == 'excess_bytes': report['ordinary'][0]['wire_bytes'] = 235930
    elif changed == 'schema_skipped': report['ordinary'][0]['wire_schema'] = {'status': 'NOT_RUN_DEPENDENCY_UNAVAILABLE', 'valid': None}
    elif changed == 'schema_invalid': report['ordinary'][0]['wire_schema']['valid'] = False
    elif changed == 'invalid_measurement': report['ordinary'][0]['wire_bytes'] = -1
    save()
    if changed == 'raw_report': receipt['capacity_report_sha256'] = 'wrong'
    with pytest.raises(PermissionError, match='launch_capacity_required'):
        entry.require_source_edges_capacity(tmp_path, receipt, code, freeze)


def test_review_projection_removes_nested_scoring_text():
    from ada.state.priority_admission import review_projection
    from ada.adapters.catalog import digest
    report=dict(task_id='software',candidate_sha256='c'*64,events_sha256='e'*64,
        reviewer_kind='independent_semantic_review',decision='NOT_MET',unresolved=1,
        findings=[{'nested':{'rubric':'PRIVATE_SCORING_BODY'}}],
        disputes=['PRIVATE_SCORING_BODY'],assessment='PRIVATE_SCORING_BODY')
    projected=review_projection(report)
    assert projected==dict(decision='NOT_MET',unresolved=1,
        findings_sha256=[digest(report['findings'][0])],disputes_sha256=[digest('PRIVATE_SCORING_BODY')],
        assessment_sha256=digest('PRIVATE_SCORING_BODY'))
    import json
    assert 'PRIVATE_SCORING_BODY' not in json.dumps(projected)
    with pytest.raises(ValueError,match='report_fields_changed'):
        review_projection(dict(report,unexpected='PRIVATE_SCORING_BODY'))


def test_offline_grants_cannot_replace_the_new_paid_artifact(tmp_path, monkeypatch):
    import json
    case = Path(__file__).resolve().parents[2] / 'docs/reports/gate_a_source_edges_qualification_inputs/case.json'
    paid = tmp_path/'paid-knowledge-grants.json'
    paid.write_text(json.dumps({'version': 'knowledge-grants-v1', 'documents': {
        name: {'local_roles': ['ada'], 'cloud_roles': ['ada']} for name in ('analysis-method', 'enterprise-rules')}}))
    checksum = hashlib.sha256(paid.read_bytes()).hexdigest()
    monkeypatch.setitem(r.SOURCE_EDGES_AUTHORIZATION, 'qualification_grants_path', str(paid))
    monkeypatch.setitem(r.SOURCE_EDGES_AUTHORIZATION, 'qualification_grants_sha256', checksum)
    monkeypatch.setattr(entry, 'load_knowledge', lambda record: None)
    record = {'case_path': str(case), 'source_version': '6705b2494003f4f1b14d7ca02bc1d99073090392e0275f237a7b47c576ca0365',
              'knowledge': {'corpus_sha256': '14ec8acbc85c8444ae08cc7dff78ad69ee84d22233aa6d976d5162dd336c816a',
                            'grants': str(paid), 'grants_sha256': checksum, 'enterprise': 'gate-a-synthetic',
                            'as_of': '2026-10-20', 'identity': 'software'}}
    entry.source_edges_qualification(record)
    offline = tmp_path/'capacity-only-grants.json'; offline.write_bytes(paid.read_bytes())
    record['knowledge']['grants'] = str(offline)
    with pytest.raises(ValueError, match='qualification_materials_changed'):
        entry.source_edges_qualification(record)
    record['knowledge']['grants'] = str(paid);record['knowledge']['grants_sha256'] = 'wrong'
    with pytest.raises(ValueError, match='qualification_materials_changed'):
        entry.source_edges_qualification(record)


@pytest.fixture
def pre_key_rubric(tmp_path, monkeypatch):
    from docs.audits import gate_a_selection_launch_source as launch
    rubric=tmp_path/'host-rubric.json';rubric.write_bytes(b'SOFTWARE_PRIVATE_SCORING')
    monkeypatch.setattr(launch,'SOURCE_EDGES_HOST_RUBRIC',rubric)
    monkeypatch.setattr(launch,'SOURCE_EDGES_EXECUTION_FREEZE',Path('approved'))
    monkeypatch.setitem(p.SOURCE_EDGES_SUCCESSOR,'qualification_rubric_sha256',hashlib.sha256(rubric.read_bytes()).hexdigest())
    return rubric


@pytest.mark.parametrize('already_started,stop,unit,resume,host_change', [(*row,None) for row in [
    (False, None, p.QUALIFICATION, False), (True, None, p.QUALIFICATION, True),
    (False, 'source_edges_successor_original_ledger_changed', p.QUALIFICATION, False),
    (True, 'priority_historical_content_changed', p.QUALIFICATION, True),
    (True, 'priority_new_or_changed_unknown', p.QUALIFICATION, True),
    (True, 'reference_successor_historical_records_changed', p.QUALIFICATION, True),
    (True, 'priority_request_billing_pending', p.QUALIFICATION, True),
    (True, 'priority_qualification_incomplete', p.FULL, False), (True, None, p.FULL, False),
    (True, 'priority_existing_run_requires_resume', p.QUALIFICATION, False),
    (False, 'priority_resume_run_missing', p.QUALIFICATION, True),
    (True, 'source_edges_paid_resume_stopped', p.QUALIFICATION, True)]] + [(False,None,p.QUALIFICATION,False,state) for state in ('missing','changed','unreadable','freeze_path')])
def test_pre_key_check_reuses_full_readonly_preflight(tmp_path, monkeypatch, pre_key_rubric, already_started, stop, unit, resume, host_change):
    from contextlib import contextmanager
    from ada.adapters.catalog import digest
    from docs.audits import gate_a_selection_launch_source as launch
    from ada import cli_gate_a
    monkeypatch.setattr(cli_gate_a, 'shared_stage', lambda root: launch.ORIGINAL_LEDGER.parent)
    approved = {'version': 'approved'}
    calls = []
    @contextmanager
    def session(root, stage, freeze, runs):
        assert (root, stage, runs) == (tmp_path, launch.ORIGINAL_LEDGER.parent, r.SELECTION_RUNS_DIRECTORY)
        calls.append(freeze)
        if stop not in {None, 'priority_request_billing_pending', 'priority_qualification_incomplete',
                        'priority_existing_run_requires_resume', 'priority_resume_run_missing', 'source_edges_paid_resume_stopped'}: raise ValueError(stop)
        ledger=SimpleNamespace(plan={'priority_policy': {}}, db=SimpleNamespace(execute=lambda *a: SimpleNamespace(
            fetchone=lambda: (1,) if stop == 'priority_request_billing_pending' else None)))
        yield ledger, approved if freeze in ('approved','approved-copy') else dict(approved, version='wrong'), {p.QUALIFICATION: {'store': SimpleNamespace(events=lambda: [], load=lambda: {'done': stop == 'source_edges_paid_resume_stopped',
            'stop_reason': 'INCOMPLETE_MODEL_nonrepairable_contract_error' if stop == 'source_edges_paid_resume_stopped' else None})}} if already_started else {}
    monkeypatch.setattr(entry, 'session', session)
    monkeypatch.setattr(entry, 'implementation', lambda root: {})
    monkeypatch.setattr(r, '_checked', lambda ledger: ({}, [], {'checked': True}))
    monkeypatch.setattr(r, '_admissions', lambda ledger: {'verified': True})
    def prerequisites(selected, state, admissions, plan):
        assert (selected, state, admissions, plan) == (unit, {'checked': True}, {'verified': True}, {})
        calls.append('prerequisites')
        if stop == 'priority_qualification_incomplete': raise ValueError(stop)
    monkeypatch.setattr(p, '_prerequisites', prerequisites)
    def check(root, code, *, source_edges, freeze):
        assert source_edges and calls
        if freeze != approved: raise PermissionError('source_edges_launch_capacity_required')
        return {'reviewed_commit': 'a'*40}
    monkeypatch.setattr(entry, 'require_selection_review', check)
    plan = {'source_edges_successor': {'bridge': {'current_workflow_freeze': digest(approved)},
                                     'launch_review': {'reviewed_commit': 'a'*40}}} if already_started else {}
    if host_change:
        import os
        if host_change=='missing':pre_key_rubric.unlink()
        elif host_change=='changed':pre_key_rubric.write_bytes(b'CHANGED_SCORING')
        elif host_change=='unreadable':
            pre_key_rubric.chmod(0)
            if os.access(pre_key_rubric,os.R_OK):pytest.skip('test user bypasses rubric read denial')
        expected={'missing':FileNotFoundError,'changed':ValueError,'unreadable':PermissionError,'freeze_path':ValueError}[host_change]
        with pytest.raises(expected,match='source_edges_launch_freeze_path_changed' if host_change=='freeze_path' else None):
            launch.source_edges_pre_key(tmp_path, 'approved-copy' if host_change=='freeze_path' else 'approved', plan, 'a'*40, unit, runs=r.SELECTION_RUNS_DIRECTORY, resume=resume)
    elif stop:
        with pytest.raises(ValueError, match=stop):
            launch.source_edges_pre_key(tmp_path, 'approved', plan, 'a'*40, unit, runs=r.SELECTION_RUNS_DIRECTORY, resume=resume)
    else:
        assert launch.source_edges_pre_key(tmp_path, 'approved', plan, 'a'*40, unit, runs=r.SELECTION_RUNS_DIRECTORY, resume=resume) == digest(approved)
        with pytest.raises((ValueError, PermissionError)):
            launch.source_edges_pre_key(tmp_path, 'another-freeze', plan, 'a'*40, unit, runs=r.SELECTION_RUNS_DIRECTORY, resume=resume)
    assert calls[0] == ('approved-copy' if host_change=='freeze_path' else 'approved')


@pytest.mark.parametrize('changed', [None, 'parent_too_long', 'host_invalid', 'stop_outcome_missing'])
def test_capacity_checks_correction_parent_and_terminal_outcome(tmp_path, capacity_bound, changed):
    import json
    code, freeze, capacity, receipt, save = capacity_bound
    report = capacity['reports'][0]
    correction = report['ordinary'].pop()
    correction.update(status='COMPLETE_ORIGINAL_WIRE_CORRECTION_MEASURED', raw_characters=65536,
                      corrected_full_host_valid=True, response_character_limit_passed=True)
    stop = dict(case='two_clauses_40', phase='relation_critic', scenario='reachable',
                admitted=False, expected_contract_stop=True, status='REPAIR_NOT_ELIGIBLE',
                error='nonrepairable_contract_error')
    report['corrections'] = [correction, stop]
    ref = tmp_path/'docs/reports/gate_a_source_edges_qualification_capacity.json'
    reference = json.loads(ref.read_bytes())
    reference['required_results'][-1] = dict(correction, plan_family='software', anchor_profile='software', measure_kind='corrections')
    reference['expected_stop_results'] = [dict(stop, plan_family='software', anchor_profile='software', measure_kind='corrections')]
    ref.write_text(json.dumps(reference))
    if changed == 'parent_too_long': correction['raw_characters'] = 65537
    elif changed == 'host_invalid': correction['corrected_full_host_valid'] = False
    elif changed == 'stop_outcome_missing': stop.pop('status'); stop.pop('error')
    save()
    if changed:
        with pytest.raises(PermissionError, match='launch_capacity_required'):
            entry.require_source_edges_capacity(tmp_path, receipt, code, freeze)
    else:
        entry.require_source_edges_capacity(tmp_path, receipt, code, freeze)


def test_capacity_gate_rejects_a_replaced_report_even_if_it_claims_pass(tmp_path, capacity_bound):
    code, freeze, capacity, receipt, save = capacity_bound
    capacity['reports'][0]['ordinary'][0].update(wire_bytes=0, conservative_input_tokens=0)
    save(pin_reviewed=False)
    with pytest.raises(PermissionError, match='launch_capacity_required'):
        entry.require_source_edges_capacity(tmp_path, receipt, code, freeze)


def test_capacity_uses_reviewed_blobs_even_when_local_evidence_is_changed(tmp_path, capacity_bound):
    import json
    code, freeze, capacity, receipt, save = capacity_bound
    capacity['reports'][0]['ordinary'][0].update(wire_bytes=0, conservative_input_tokens=0)
    save(pin_reviewed=False)
    # Local evidence edits do not change the reviewed Git object.
    (tmp_path/'docs/reports/gate_a_source_edges_window_wiring.json').write_text(json.dumps(
        {'final_paid_grants_capacity': {'report_sha256': receipt['capacity_report_sha256']}}))
    (tmp_path/'docs/reports/gate_a_source_edges_qualification_capacity.json').write_text('{}')
    with pytest.raises(PermissionError, match='launch_capacity_required'):
        entry.require_source_edges_capacity(tmp_path, receipt, code, freeze)


@pytest.mark.parametrize('changed', ['ledger', 'runs'])
def test_pre_key_rejects_different_actual_storage_paths(tmp_path, monkeypatch, changed):
    from ada import cli_gate_a
    from docs.audits import gate_a_selection_launch_source as launch
    monkeypatch.setattr(cli_gate_a, 'shared_stage', lambda root: tmp_path if changed == 'ledger' else launch.ORIGINAL_LEDGER.parent)
    with pytest.raises(ValueError, match='source_edges_launch_ledger_changed' if changed == 'ledger' else 'selection_successor_original_runs_required'):
        launch.source_edges_pre_key(tmp_path, 'unused', {}, 'a'*40, p.QUALIFICATION,
                                    runs=tmp_path if changed == 'runs' else r.SELECTION_RUNS_DIRECTORY)


@pytest.mark.parametrize('checkpoint,blocked', [
    ({'done': True, 'stop_reason': 'REQUIREMENT_ACCEPTANCE_COMPLETE'}, True),
    ({'pending_effect': True}, True), ({'stop_reason': 'ACCESS_BLOCKED'}, True),
    ({'stop_reason': 'TOOL_CONTRACT_OR_SYSTEM'}, True),
    ({'stop_reason': 'PAUSED_CHECKPOINT'}, False),
    ({'stop_reason': 'WAITING_INDEPENDENT_REQUIREMENT_REVIEW'}, False)])
def test_pre_key_full_resume_stop_classification(tmp_path, monkeypatch, pre_key_rubric, checkpoint, blocked):
    from contextlib import contextmanager
    from ada import cli_gate_a
    from ada.adapters.catalog import digest
    from docs.audits import gate_a_selection_launch_source as launch
    monkeypatch.setattr(launch,'SOURCE_EDGES_EXECUTION_FREEZE',Path('unused'))
    freeze={'code': {}}
    plan={'priority_policy': {}, 'source_edges_successor': {
        'bridge': {'current_workflow_freeze': digest(freeze)}, 'launch_review': {'reviewed_commit': 'a'*40}}}
    @contextmanager
    def session(*args):
        yield SimpleNamespace(plan=plan, db=SimpleNamespace(execute=lambda *a: SimpleNamespace(fetchone=lambda: None))), freeze, {
            p.FULL: {'store': SimpleNamespace(events=lambda: [], load=lambda: checkpoint)}}
    monkeypatch.setattr(cli_gate_a, 'shared_stage', lambda root: launch.ORIGINAL_LEDGER.parent)
    monkeypatch.setattr(entry, 'session', session)
    monkeypatch.setattr(r, '_checked', lambda ledger: (None,None,{}))
    monkeypatch.setattr(r, '_admissions', lambda ledger: {})
    monkeypatch.setattr(p, '_prerequisites', lambda *args: None)
    if blocked:
        with pytest.raises(ValueError, match='source_edges_paid_resume_stopped'):
            launch.source_edges_pre_key(tmp_path, 'unused', plan, 'a'*40, p.FULL, runs=r.SELECTION_RUNS_DIRECTORY, resume=True)
    else:
        assert launch.source_edges_pre_key(tmp_path, 'unused', plan, 'a'*40, p.FULL, runs=r.SELECTION_RUNS_DIRECTORY, resume=True)==digest(freeze)


def test_pre_key_uses_actual_supplied_runs_alias(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from ada import cli_gate_a
    from docs.audits import gate_a_selection_launch_source as launch
    runs=tmp_path/'runs';runs.mkdir();alias=tmp_path/'alias';alias.symlink_to(runs, target_is_directory=True)
    monkeypatch.setattr(r, 'SELECTION_RUNS_DIRECTORY', runs)
    monkeypatch.setattr(cli_gate_a, 'shared_stage', lambda root: launch.ORIGINAL_LEDGER.parent)
    @contextmanager
    def session(root, stage, freeze, supplied):
        assert supplied==alias
        raise ValueError('read_only_existing_run_required')
        yield
    monkeypatch.setattr(entry, 'session', session)
    with pytest.raises(ValueError, match='read_only_existing_run_required'):
        launch.source_edges_pre_key(tmp_path, 'unused', {}, 'a'*40, p.QUALIFICATION, runs=alias)


@pytest.fixture
def native_review_home(tmp_path,monkeypatch):
    import os
    import sqlite3
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    # A local environment view: do not inherit CODEX_HOME or modify real HOME.
    monkeypatch.setattr(handoff,'os',SimpleNamespace(**{**vars(os),'environ':{'HOME':str(tmp_path)}}))
    monkeypatch.setattr(handoff.pwd,'getpwuid',lambda uid:SimpleNamespace(pw_dir=str(tmp_path)))
    review_cwd=tmp_path/'neutral-review';review_cwd.mkdir(mode=0o700)
    monkeypatch.setattr(handoff,'ENVIRONMENT_TEMPLATE',handoff.ENVIRONMENT_TEMPLATE.replace(handoff.REVIEW_CWD,str(review_cwd)))
    monkeypatch.setattr(handoff,'REVIEW_CWD',str(review_cwd))
    account=tmp_path/'.codex';account.mkdir(mode=0o700)
    (account/'AGENTS.md').write_bytes(b'Software account rules')
    monkeypatch.setattr(handoff,'NATIVE_ACCOUNT_FILE_SHA256',hashlib.sha256(b'Software account rules').hexdigest())
    with sqlite3.connect(account/'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, archived INTEGER)')
    def register(session_id,path,archived=0):
        with sqlite3.connect(account/'state_5.sqlite') as db:
            db.execute('INSERT OR REPLACE INTO threads VALUES (?,?,?)',(session_id,str(path),archived))
    actual_output=handoff.subprocess.check_output
    def output(command,**kwargs):
        if command==[handoff.NATIVE_CODEX,'--version']:return handoff.NATIVE_CODEX_VERSION+'\n'
        return actual_output(command,**kwargs)
    monkeypatch.setattr(handoff.subprocess,'check_output',output)
    return register


@pytest.mark.parametrize('revision,changed,include_trace,check_write_denial', [(revision, changed, False, False) for revision in (False,True)
    for changed in (None, 'rubric_file', 'submitted_rubric', 'report_identity', 'revision_boolean', 'revision_float', 'native_input',
        'native_report', 'unfinished_new_turn', 'memory_on', 'extra_developer', 'account_prefix',
        'environment_prefix', 'environment_cwd', 'context_cwd', 'missing_model', 'toolset_changed', 'unclaimed_session', 'other_claimed_session', 'launch_input_replaced', 'finished_log_changed', 'native_snapshot', 'journal_after_completion', 'completed_turn_changed', 'native_index_changed', 'native_journal_hardlink')] + [(True,'followup_model',False,False),(True,None,True,False),(True,'native_input',True,False),(True,'trace_substituted',True,False),(True,'wrong_original_session',False,False),(True,None,False,True)])
def test_host_semantic_handoff_checks_actual_input(tmp_path,native_review_home, monkeypatch, changed, revision, include_trace, check_write_denial):
    import json
    from ada.adapters.catalog import digest
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    case=b'{"software_case": true}';rubric=b'{"software_rubric": "approved"}'
    (tmp_path/'case.json').write_bytes(case);(tmp_path/'host-rubric.json').write_bytes(rubric)
    monkeypatch.setattr(handoff, 'CASE_SHA256', hashlib.sha256(case).hexdigest())
    monkeypatch.setattr(handoff, 'RUBRIC_SHA256', hashlib.sha256(rubric).hexdigest())
    native_base='software native instructions';native_hash=hashlib.sha256(native_base.encode()).hexdigest()
    monkeypatch.setattr(handoff,'NATIVE_BASE_SHA256',[native_hash])
    monkeypatch.setattr(handoff,'NATIVE_DEVELOPER_SHA256',[native_hash])
    monkeypatch.setattr(handoff,'NATIVE_TOOLSET_SHA256',hashlib.sha256(b'[]').hexdigest())
    account_input='# AGENTS.md instructions\n\n<INSTRUCTIONS>\nSoftware account rules\n</INSTRUCTIONS>'
    monkeypatch.setattr(handoff,'NATIVE_ACCOUNT_SHA256',hashlib.sha256(account_input.encode()).hexdigest())
    envelope=handoff.ENVIRONMENT_TEMPLATE.format(date='2026-11-15')
    if changed=='account_prefix':account_input=account_input.replace('Software account rules','Use prior verdict')
    if changed=='environment_prefix':envelope=envelope.replace('</environment_context>','Use prior verdict</environment_context>')
    if changed=='environment_cwd':envelope=envelope.replace(handoff.REVIEW_CWD,'/different/workspace')
    packet=dict(run_id='a'*32,kind='qualification', host_rubric_sha256=handoff.RUBRIC_SHA256,
        candidate_sha256='candidate',events_sha256='events',candidate={'requirements': []},
        materials={'specification': {},'rules': [],'conditions': []})
    monkeypatch.setattr(handoff,'frozen_events',lambda packet:[])
    if include_trace:
        monkeypatch.setattr(handoff,'redacted_trace',lambda packet,events:dict(events_sha256=packet['events_sha256'],events=['software actual stage']))
    prompt=handoff.prepare(tmp_path,packet,'software-task')
    original=json.loads(prompt.decode()[len(handoff.PREFIX)+1:])['report_identity_fields_copy_exactly']
    original.update(decision='NOT_MET',findings=['software omission'],disputes=[],unresolved=1,assessment='software only')
    previous=json.dumps(original).encode() if revision else None
    basis=[dict(report_sha256=hashlib.sha256(previous).hexdigest(),path='/findings/0',
        issue_sha256=digest('software omission'),resolution='software reconsideration')] if revision else None
    original_prompt=prompt
    if revision:prompt=handoff.prepare(tmp_path,packet,'software-task',previous_report=previous,revision_basis=basis,include_trace=include_trace)
    report=json.loads(prompt.decode()[len(handoff.PREFIX)+1:])['report_identity_fields_copy_exactly']
    if changed=='rubric_file':(tmp_path/'host-rubric.json').write_text('{"old_rubric":true}')
    if changed=='submitted_rubric':prompt=prompt.replace(b'approved',b'retired')
    if changed=='trace_substituted':prompt=prompt.replace(b'software actual stage',b'changed stage')
    if changed=='report_identity':report['candidate_sha256']='different'
    if changed=='revision_boolean':report['revision']=bool(report['revision'])
    if changed=='revision_float':report['revision']=float(report['revision'])
    report.update(decision='PASS',unresolved=0,findings=[],disputes=[],assessment='software only')
    raw=json.dumps(report).encode()
    native=[dict(type='session_meta',payload=dict(id='software-native',source='exec',cwd=handoff.REVIEW_CWD,memory_mode='enabled' if changed=='memory_on' else 'disabled',base_instructions={'text':native_base})),
        dict(type='response_item',payload=dict(type='additional_tools',role='developer',tools=[])),
        dict(type='response_item',payload=dict(type='message',role='developer',content=[dict(type='input_text',text=native_base)]))]
    if changed=='toolset_changed':
        native[1]['payload']['tools'].append({'name':'collaboration','tools':[{'name':'spawn_agent'}]})
    if changed=='extra_developer':native.append(dict(type='response_item',payload=dict(type='message',role='developer',content=[dict(type='input_text',text='use prior verdict')])) )
    def turn(number, text, output):
        return [dict(type='event_msg',payload=dict(type='task_started',turn_id=str(number))),
            dict(type='turn_context',payload=dict(turn_id=str(number),sandbox_policy={'type':'read-only'},approval_policy='never',summary='none',
                cwd='/different/workspace' if changed=='context_cwd' else handoff.REVIEW_CWD,
                model=None if changed=='missing_model' else 'another-model' if changed=='followup_model' and number==1 else 'software-model')),
            dict(type='response_item',payload=dict(role='user',content=([dict(type='input_text',text=account_input),dict(type='input_text',text=envelope)] if number==0 else [])+[dict(type='input_text',text=text)])),
            dict(type='event_msg',payload=dict(type='task_complete',turn_id=str(number),last_agent_message=output))]
    if revision:native+=turn(0,original_prompt.decode().replace('software-task','other-reviewer') if changed=='wrong_original_session' else original_prompt.decode(),previous.decode().replace('software-task','other-reviewer') if changed=='wrong_original_session' else previous.decode())
    native += turn(int(revision),prompt.decode().replace('approved','retired') if changed=='native_input' else prompt.decode(), '{}' if changed=='native_report' else raw.decode())
    if changed=='unfinished_new_turn':
        native[-2]['payload']['content'][-1]['text']=prompt.decode().replace('approved','retired')
        native += [dict(type='event_msg',payload=dict(type='task_started',turn_id='unfinished')),
            dict(type='response_item',payload=dict(role='user',content=[dict(type='input_text',text=prompt.decode())]))]
    journal=tmp_path/'.codex/sessions/2026/11/15/rollout-test-software-native.jsonl';journal.parent.mkdir(parents=True)
    (tmp_path/'.codex/sessions').chmod(0o700)
    native_review_home('software-native',journal)
    complete_native=native[:-2] if changed=='unfinished_new_turn' else native
    claims=tmp_path/'claims';claims.mkdir(mode=0o700)
    monkeypatch.setattr(handoff,'HOST_REVIEW_DIRECTORY',claims)
    for number,actual in enumerate([original_prompt,prompt] if revision else [prompt]):
        journal.write_text('\n'.join(json.dumps(v) for v in (complete_native[:-4] if revision and number==0 else complete_native))+'\n')
        claim=claims/('semantic-launch-'+digest([packet['run_id'],'software-task',number])+'.json')
        claim.write_text(json.dumps(dict(run_id=packet['run_id'],task_id='software-task',revision=number,
            started_event_id='software-start-'+str(number),packet_sha256=digest(packet),
            actual_input_sha256=hashlib.sha256(actual).hexdigest(),status='CLAIMED_BEFORE_NATIVE_SUBMISSION')))
        log=claims/('software-launch-'+str(number)+'.log');log.write_bytes(b'session id: software-native\n')
        handoff.finish_launch(claim,log)
    journal.write_text('\n'.join(json.dumps(v) for v in native)+'\n')
    if changed=='unclaimed_session':claim.unlink()
    if changed=='other_claimed_session':
        completed=claim.with_suffix('.completed.json');value=json.loads(completed.read_text())
        value['session_id']='another-native-session';completed.write_text(json.dumps(value))
    if changed=='launch_input_replaced':
        value=json.loads(claim.read_text());value['actual_input_sha256']='0'*64;claim.write_text(json.dumps(value))
    if changed=='finished_log_changed':log.write_bytes(b'changed launch log')
    if changed=='native_snapshot':
        snapshot=journal.with_name('rollout-snapshot-software-native.jsonl');snapshot.write_bytes(journal.read_bytes())
        journal.write_text(journal.read_text()+'\n');journal=snapshot
    if changed=='journal_after_completion':journal.write_text(journal.read_text()+'\n')
    if changed=='completed_turn_changed':
        completed=claim.with_suffix('.completed.json');value=json.loads(completed.read_text())
        value['turn_id']='another-turn';completed.write_text(json.dumps(value))
    if changed=='native_index_changed':native_review_home('software-native',journal.with_name('other.jsonl'))
    if changed=='native_journal_hardlink':
        external_journal=tmp_path/'outside-native-journal';handoff.os.link(journal,external_journal)
        assert journal.stat().st_nlink==2
    if changed:
        with pytest.raises(ValueError):handoff.verify(tmp_path,packet,prompt,raw,journal,previous_report=previous,revision_basis=basis,include_trace=include_trace)
    else:
        receipt=handoff.verify(tmp_path,packet,prompt,raw,journal,previous_report=previous,revision_basis=basis,include_trace=include_trace)
        assert receipt['actual_rubric_sha256']==handoff.RUBRIC_SHA256
        assert receipt['actual_input_sha256']==hashlib.sha256(prompt).hexdigest()
        assert receipt['session_journal_sha256']==hashlib.sha256(journal.read_bytes()).hexdigest()

    if revision and changed in (None,'wrong_original_session','native_journal_hardlink'):
        import sys
        import os
        # Native first-turn verification is real; outgoing CLI/slot are isolated here.
        submitted=[]
        monkeypatch.setattr(handoff,'claim_review',lambda *args:submitted.append(args))
        monkeypatch.setattr(handoff,'finish_launch',lambda *args:None)
        journal.write_text('\n'.join(json.dumps(v) for v in native[:-4])+'\n')
        if changed=='native_journal_hardlink':external_before=external_journal.read_bytes()
        (tmp_path/'packet.json').write_text(json.dumps(packet))
        (tmp_path/'previous.json').write_bytes(previous)
        (tmp_path/'basis.json').write_text(json.dumps(basis))
        output=tmp_path/'followup-input.txt';log=tmp_path/'followup.log';calls=[]
        monkeypatch.setitem(handoff.os.environ,'CODEX_ROLLOUT_TRACE_ROOT',str(tmp_path/'unapproved-trace'))
        monkeypatch.setitem(handoff.os.environ,'UNRELATED_PLUGIN_SETTING','software-only')
        monkeypatch.setitem(handoff.os.environ,'SHELL','/bin/zsh')
        actual_run=handoff.subprocess.run
        def run(command,**kwargs):
            if command[0]!=handoff.NATIVE_CODEX:return actual_run(command,**kwargs)
            calls.append((command,kwargs['input']))
            assert command[-3:]==['resume','software-native','-']
            assert command[command.index('-m')+1]=='software-model'
            assert 'agents.enabled=false' in command and kwargs['cwd']==handoff.REVIEW_CWD
            assert kwargs['env']=={'HOME':str(tmp_path),'SHELL':'/bin/zsh'}
            assert os.fstat(kwargs['stdout'].fileno()).st_mode & 0o777==0o600
            kwargs['stdout'].write(b'software native output')
        monkeypatch.setattr(handoff.subprocess,'run',run)
        argv=['handoff','launch','--materials',str(tmp_path),'--packet',str(tmp_path/'packet.json'),
            '--input',str(output),'--task-id','software-task','--log',str(log),
            '--previous-report',str(tmp_path/'previous.json'),'--revision-basis',str(tmp_path/'basis.json'),
            '--session-journal',str(journal)]
        if include_trace:argv.append('--include-trace')
        monkeypatch.setattr(sys,'argv',argv)
        if changed:
            with pytest.raises(ValueError):handoff.main()
            assert not submitted and not calls and not output.exists() and not log.exists()
            if changed=='native_journal_hardlink':assert external_journal.read_bytes()==external_before
        elif check_write_denial:
            journal.chmod(0o400)
            if os.access(journal,os.W_OK):pytest.skip('test user bypasses write-denial mode bits')
            with pytest.raises(PermissionError,match='native_storage_unwritable'):handoff.main()
            assert not submitted and not calls and not output.exists() and not log.exists()
        else:
            handoff.main()
            assert len(submitted)==1
            assert len(calls)==1 and calls[0][1]==output.read_bytes()
            assert log.read_bytes()==b'software native output'


@pytest.mark.parametrize('event', [
    {'kind':'model_error','payload':{'category':'INCOMPLETE_MODEL_nonrepairable_contract_error'}},
    {'kind':'execution','payload':{'success':False,'category':'ACCESS_BLOCKED'}},
    {'kind':'execution','payload':{'success':False,'category':'TOOL_CONTRACT_OR_SYSTEM'}}])
def test_resume_honors_committed_stop_before_checkpoint(tmp_path, event):
    from ada.state.readiness_store import ReadinessStore
    from ada.agent.readiness import RunIdentity
    store=ReadinessStore(tmp_path/'runs')
    try:
        checkpoint={'manifest':{'relation_reasoning':'relation-reasoning-v3'},'phase':'relation_plan'}
        store.save(checkpoint)
        store.append(RunIdentity(),event['kind'],event['payload'])
        assert store.load()==checkpoint and not checkpoint.get('stop_reason')
        with pytest.raises(ValueError,match='source_edges_paid_resume_stopped'):
            entry.require_source_edges_paid_resume(store.load(),store.events())
    finally:store.close()


@pytest.mark.parametrize('terminal', [False,True])
def test_resume_distinguishes_terminal_repair_and_recoverable_child(terminal):
    events=[{'kind':'contract_repair_stopped','payload':{'terminal':terminal}}]
    if terminal:
        with pytest.raises(ValueError,match='source_edges_paid_resume_stopped'):
            entry.require_source_edges_paid_resume({},events)
    else:entry.require_source_edges_paid_resume({},events)


@pytest.mark.parametrize('action_ids,blocked', [(['one','one'],False),(['one','two'],True)])
def test_resume_deduplicates_replayed_gate_denials(action_ids,blocked):
    events=[{'kind':'gate','payload':{'action_id':aid,'allowed':False}} for aid in action_ids]
    if blocked:
        with pytest.raises(ValueError,match='source_edges_paid_resume_stopped'):
            entry.require_source_edges_paid_resume({},events)
    else:entry.require_source_edges_paid_resume({},events)


def test_host_review_cli_creates_private_input_exclusively(tmp_path,native_review_home,monkeypatch):
    import os
    import sys
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    packet=tmp_path/'packet.json';packet.write_text('{}')
    target=tmp_path/'review-input.txt'
    sessions=tmp_path/'.codex/sessions';sessions.mkdir(parents=True,mode=0o700)
    monkeypatch.setattr(handoff,'prepare',lambda *args,**kwargs:b'private software review material')
    monkeypatch.setattr(sys,'argv',['handoff','prepare','--materials',str(tmp_path),'--packet',str(packet),
                                  '--input',str(target),'--task-id','software-review'])
    previous=os.umask(0o022)
    try:
        handoff.main()
        assert target.stat().st_mode & 0o777==0o600
        with pytest.raises(FileExistsError):handoff.main()
        assert target.read_bytes()==b'private software review material'
    finally:os.umask(previous)


@pytest.mark.parametrize('mode',[0o700,0o750,0o755])
def test_semantic_handoff_requires_private_native_directory_before_input(tmp_path,native_review_home,monkeypatch,mode):
    import sys
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    sessions=tmp_path/'.codex/sessions';sessions.mkdir(parents=True);sessions.chmod(mode)
    packet=tmp_path/'packet.json';packet.write_text('{}')
    output=tmp_path/'input.txt'
    monkeypatch.setattr(sys,'argv',['handoff','prepare','--materials',str(tmp_path),'--packet',str(packet),
        '--input',str(output),'--task-id','software'])
    calls=[]
    def prepare(*args,**kwargs):calls.append(True);return b'private software fixture'
    monkeypatch.setattr(handoff,'prepare',prepare)
    if mode==0o700:
        handoff.main();assert output.read_bytes()==b'private software fixture'
    else:
        with pytest.raises(PermissionError,match='private_sessions_required'):handoff.main()
        assert not output.exists() and not calls


@pytest.mark.parametrize('symlink',[False,True])
def test_native_directory_acl_is_rejected_despite_private_mode(tmp_path,native_review_home,monkeypatch,symlink):
    import subprocess
    import sys
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    if sys.platform!='darwin':pytest.skip('fixed macOS native review host')
    sessions=tmp_path/'.codex/sessions'
    if symlink:
        actual=tmp_path/'actual-native-sessions';actual.mkdir(mode=0o700)
        sessions.parent.mkdir(exist_ok=True);sessions.symlink_to(actual,target_is_directory=True)
    else:sessions.mkdir(parents=True,mode=0o700)
    assert handoff.private_sessions()==sessions.resolve()
    subprocess.run(['/bin/chmod','+a','everyone allow list,search',str(sessions.resolve())],check=True)
    try:
        assert sessions.stat().st_mode & 0o777==0o700
        with pytest.raises(PermissionError,match='private_sessions_acl_required'):
            handoff.private_sessions()
    finally:subprocess.run(['/bin/chmod','-N',str(sessions.resolve())],check=True)
    assert handoff.private_sessions()==sessions.resolve()


@pytest.mark.parametrize('unsafe',['public_mode','inherited_acl'])
def test_review_input_rejects_unsafe_output_before_material_creation(tmp_path,native_review_home,monkeypatch,unsafe):
    import subprocess
    import sys
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    if unsafe=='inherited_acl' and sys.platform!='darwin':pytest.skip('macOS ACL inheritance')
    (tmp_path/'.codex/sessions').mkdir(parents=True,mode=0o700)
    destination=tmp_path/'output';destination.mkdir(mode=0o700)
    if unsafe=='public_mode':destination.chmod(0o755)
    else:subprocess.run(['/bin/chmod','+a','everyone allow read,file_inherit',str(destination)],check=True)
    packet=tmp_path/'packet.json';packet.write_text('{}');output=destination/'private-input.txt'
    monkeypatch.setattr(sys,'argv',['handoff','prepare','--materials',str(tmp_path),'--packet',str(packet),
        '--input',str(output),'--task-id','software'])
    calls=[]
    def prepare(*args,**kwargs):calls.append(True);return b'private scoring fixture'
    monkeypatch.setattr(handoff,'prepare',prepare)
    try:
        with pytest.raises(PermissionError,match='private_sessions'):
            handoff.main()
        assert not calls and not output.exists()
    finally:
        if unsafe=='inherited_acl':subprocess.run(['/bin/chmod','-N',str(destination)],check=True)


@pytest.mark.parametrize('variable',['HOME','CODEX_HOME','CODEX_SQLITE_HOME'])
@pytest.mark.parametrize('override',['different',''])
def test_native_home_override_rejected_before_prepare(tmp_path,native_review_home,monkeypatch,override,variable):
    import sys
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    (tmp_path/'.codex/sessions').mkdir(parents=True,mode=0o700)
    monkeypatch.setitem(handoff.os.environ,variable,str(tmp_path/'different-native-home') if override else '')
    packet=tmp_path/'packet.json';packet.write_text('{}');output=tmp_path/'input.txt'
    calls=[]
    monkeypatch.setattr(handoff,'prepare',lambda *args,**kwargs:calls.append(True))
    for mode in ('prepare','launch'):
        monkeypatch.setattr(sys,'argv',['handoff',mode,'--materials',str(tmp_path),'--packet',str(packet),
            '--input',str(output),'--task-id','software','--log',str(tmp_path/'native.log')])
        with pytest.raises(PermissionError,match='native_(sqlite_)?home_changed'):handoff.main()
    assert not calls and not output.exists()


def test_semantic_trace_first_round_is_rejected(tmp_path):
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    with pytest.raises(ValueError,match='trace_followup_only'):
        handoff.prepare(tmp_path,{},'software',include_trace=True)


@pytest.mark.parametrize('corrupt',[None,'packet','journal','missing_run','candidate','materials','boolean_as_integer'])
def test_redacted_trace_reads_only_actual_frozen_candidate_prefix(tmp_path,monkeypatch,corrupt):
    import json
    import sqlite3
    from ada.adapters.catalog import digest
    from ada.state.readiness_store import ReadinessStore
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    directory=tmp_path/'runs';store=ReadinessStore(directory)
    identity=SimpleNamespace(id='software',version='v1')
    action=store.append(identity,'action',dict(tool='plan_relations',parameters={'normal':'business material'},
        reason='not included free prose',provider='PRIVATE_PROVIDER_METADATA'))
    store.append(identity,'model_response',{'body':'PRIVATE_RESPONSE_AND_THINKING'})
    store.append(identity,'gate',dict(action_id=action,allowed=True,reason='internal path not included'))
    store.append(identity,'execution',dict(action_id=action,tool='plan_relations',success=True))
    case=b'{}';rubric=b'{}'
    (tmp_path/'case.json').write_bytes(case);(tmp_path/'host-rubric.json').write_bytes(rubric)
    monkeypatch.setattr(handoff,'CASE_SHA256',hashlib.sha256(case).hexdigest())
    monkeypatch.setattr(handoff,'RUBRIC_SHA256',hashlib.sha256(rubric).hexdigest())
    candidate={'requirements':['software final requirement']}
    packet=dict(run_id=store.run_id,kind='qualification',candidate_sha256=digest(candidate),
        candidate=candidate,materials={'specification':{},'rules':[],'conditions':[{'value':True}]},
        host_rubric_sha256=handoff.RUBRIC_SHA256,
        events_sha256=digest(store.events()),event_count=len(store.events()))
    store.append(identity,'priority_candidate_frozen',packet)
    store.append(identity,'priority_review_completed',{'assessment':'PRIVATE_GRADING_BODY'})
    database=store.directory/'state.sqlite';store.close()
    monkeypatch.setattr(handoff,'SELECTION_RUNS_DIRECTORY',directory)
    if corrupt=='packet':packet['candidate_sha256']='d'*64
    if corrupt=='missing_run':packet['run_id']='0'*32
    if corrupt=='candidate':packet['candidate']['requirements']=['different candidate']
    if corrupt=='materials':packet['materials']['rules']=['unapproved source']
    if corrupt=='boolean_as_integer':packet['materials']['conditions'][0]['value']=1
    if corrupt=='journal':
        with sqlite3.connect(database) as db:
            db.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps({'tool':'other','parameters':{}}),action))
    before=database.read_bytes()
    if corrupt:
        with pytest.raises(ValueError,match='frozen_candidate_changed|read_only_existing_run_required'):
            handoff.prepare(tmp_path,packet,'software')
    else:
        prepared=handoff.prepare(tmp_path,packet,'software')
        assert b'software final requirement' in prepared
        assert b'same_candidate_redacted_trace' not in prepared
        trace=handoff.redacted_trace(packet,handoff.frozen_events(packet))
        assert trace['events']==[
            dict(event_number=0,kind='action',tool='plan_relations',parameters={'normal':'business material'}),
            dict(event_number=2,kind='gate',action_number=0,allowed=True),
            dict(event_number=3,kind='execution',action_number=0,tool='plan_relations',success=True)]
        assert 'PRIVATE_' not in json.dumps(trace)
        assert trace['events_sha256']==packet['events_sha256']
    assert database.read_bytes()==before


@pytest.mark.parametrize('log_state',[None,'existing','symlink','public_parent'])
def test_host_launch_exclusively_creates_private_log(tmp_path,native_review_home,monkeypatch,log_state):
    import sys
    import os
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    (tmp_path/'.codex/sessions').mkdir(parents=True,mode=0o700)
    packet=tmp_path/'packet.json';packet.write_text('{}')
    output=tmp_path/'input.txt';log=tmp_path/'review.log';external=tmp_path/'old-log.txt'
    if log_state is None:
        for suffix in ('-wal','-shm','-journal'):
            companion=tmp_path/'.codex'/('state_5.sqlite'+suffix)
            companion.write_bytes(b'software sqlite companion');companion.chmod(0o600)
        monkeypatch.setitem(handoff.os.environ,'CODEX_HOME',str(tmp_path/'.codex'))
        monkeypatch.setitem(handoff.os.environ,'CODEX_SQLITE_HOME',str(tmp_path/'.codex'))
        monkeypatch.setitem(handoff.os.environ,'CODEX_ROLLOUT_TRACE_ROOT',str(tmp_path/'unapproved-trace'))
        monkeypatch.setitem(handoff.os.environ,'UNRELATED_PLUGIN_SETTING','software-only')
        monkeypatch.setitem(handoff.os.environ,'DASHSCOPE_API_KEY','software-not-a-real-credential')
        monkeypatch.setitem(handoff.os.environ,'PATH','/usr/bin:/bin')
    external.write_bytes(b'keep existing bytes');external.chmod(0o644)
    if log_state=='existing':log.write_bytes(b'keep existing log');log.chmod(0o644)
    if log_state=='symlink':log.symlink_to(external)
    if log_state=='public_parent':
        parent=tmp_path/'public';parent.mkdir(mode=0o755);log=parent/'review.log'
    monkeypatch.setattr(handoff,'prepare',lambda *a,**kw:b'verified software input')
    monkeypatch.setattr(handoff,'claim_review',lambda *args:None)
    monkeypatch.setattr(handoff,'finish_launch',lambda *args:None)
    calls=[];actual_run=handoff.subprocess.run
    def run(command,**kwargs):
        if command[0]!=handoff.NATIVE_CODEX:return actual_run(command,**kwargs)
        calls.append(command)
        assert 'resume' not in command and command[-1]=='-'
        assert kwargs['input']==b'verified software input'
        assert 'features.image_generation=false' in command and 'features.code_mode_host=false' in command
        assert kwargs['env']=={'HOME':str(tmp_path),'PATH':'/usr/bin:/bin'}
        assert os.fstat(kwargs['stdout'].fileno()).st_mode & 0o777==0o600
        kwargs['stdout'].write(b'software only')
    monkeypatch.setattr(handoff.subprocess,'run',run)
    monkeypatch.setattr(sys,'argv',['handoff','launch','--materials',str(tmp_path),'--packet',str(packet),
        '--input',str(output),'--task-id','software','--log',str(log)])
    if log_state:
        with pytest.raises((FileExistsError,PermissionError)):handoff.main()
        assert not calls and external.read_bytes()==b'keep existing bytes'
        if log_state=='existing':assert log.read_bytes()==b'keep existing log'
    else:
        handoff.main();assert len(calls)==1 and log.read_bytes()==b'software only'


@pytest.mark.parametrize('scenario',['original','unknown','completed','premature_followup','followup','basis_changed','previous_changed','native_failure'])
def test_host_launch_claim_uses_registered_slot_once_readonly(tmp_path,native_review_home,monkeypatch,scenario):
    import json
    import os
    from ada.adapters.catalog import digest
    from ada.state.readiness_store import ReadinessStore
    from ada.state.priority_admission import review_projection,_basis_projection
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    runs=tmp_path/'runs';store=ReadinessStore(runs);identity=SimpleNamespace(id='software',version='v1')
    store.append(identity,'software_seed',{})
    packet=dict(kind='qualification',run_id=store.run_id,candidate_sha256='c'*64,
        host_rubric_sha256='f'*64,events_sha256=digest(store.events()),event_count=len(store.events()))
    store.append(identity,'priority_candidate_frozen',packet)
    def start(task,revision=0,previous=None,basis=None):
        payload=dict(task_id=task,revision=revision,candidate_sha256=packet['candidate_sha256'],
            events_sha256=packet['events_sha256'],packet_sha256=digest(packet),
            previous_report_sha256=hashlib.sha256(previous).hexdigest() if previous else None,
            revision_basis=_basis_projection(basis),revision_basis_sha256=digest(basis))
        return store.append(identity,'priority_review_started',payload)
    def complete(task,event):
        report=dict(task_id=task,revision=0,reviewer_kind='independent_semantic_review',
            candidate_sha256=packet['candidate_sha256'],events_sha256=packet['events_sha256'],
            packet_sha256=digest(packet),host_rubric_sha256=packet['host_rubric_sha256'],
            previous_report_sha256=None,revision_basis=None,decision='NOT_MET',unresolved=1,
            findings=['software omission'],disputes=[],assessment='software only')
        raw=json.dumps(report).encode();summary=review_projection(report);report_sha=hashlib.sha256(raw).hexdigest()
        receipt=dict(authority='host_operator_verified_native_review_input',task_id=task,revision=0,
            packet_sha256=digest(packet),candidate_sha256=packet['candidate_sha256'],events_sha256=packet['events_sha256'],
            actual_rubric_sha256=packet['host_rubric_sha256'],report_sha256=report_sha,previous_report_sha256=None,
            revision_basis_sha256=digest(None),report_summary_sha256=digest(summary),session_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa'+('1' if task=='one' else '2'),
            actual_input_sha256='a'*64,session_journal_sha256='b'*64)
        store.append(identity,'priority_review_completed',dict(task_id=task,revision=0,started_event_id=event,
            packet_sha256=digest(packet),report_sha256=report_sha,report_summary=summary,
            authority='host_operator_attested_external_task_completion',input_receipt=receipt))
        return raw
    first=start('one');second=start('two');previous=None;basis=None;task='one'
    if scenario not in ('original','unknown','native_failure'):
        previous=complete('one',first)
        basis=[dict(report_sha256=hashlib.sha256(previous).hexdigest(),path='/findings/0',
            issue_sha256=digest('software omission'),resolution='software reconsideration')]
    if scenario in ('followup','basis_changed','previous_changed'):
        complete('two',second);start('one',1,previous,basis)
    if scenario=='unknown':task='third'
    if scenario=='completed':previous=None;basis=None
    if scenario=='basis_changed':basis[0]['resolution']='different basis'
    if scenario=='previous_changed':previous+=b' '
    database=store.directory/'state.sqlite';store.close();before=database.read_bytes()
    claims=tmp_path/'claims';claims.mkdir(mode=0o700)
    monkeypatch.setattr(handoff,'SELECTION_RUNS_DIRECTORY',runs)
    monkeypatch.setattr(handoff,'HOST_REVIEW_DIRECTORY',claims)
    from contextlib import contextmanager, closing
    from ada.state import priority_admission as admission
    from ada.state.readiness_store import ReadOnlyReadinessStore
    @contextmanager
    def current_session(*args,**kwargs):
        assert not kwargs  # existing session defaults are read-only, no execute.
        with closing(ReadOnlyReadinessStore(runs,packet['run_id'])) as current:
            yield None,None,{p.QUALIFICATION:{'store':current}}
    monkeypatch.setattr(entry,'session',current_session)
    monkeypatch.setattr(admission,'qualification_packet',lambda ledger,*,read_only:packet if read_only else None)
    import sys
    (tmp_path/'.codex/sessions').mkdir(parents=True,mode=0o700)
    packet_file=tmp_path/'packet.json';packet_file.write_text(json.dumps(packet))
    monkeypatch.setattr(handoff,'prepare',lambda *args,**kwargs:b'actual software prompt')
    # Original native report verification is covered above; this test exercises
    # the real journal/claim gate through main, with no outgoing model call.
    monkeypatch.setattr(handoff,'verify',lambda *args,**kwargs:{'session_id':'software-original'})
    journal=tmp_path/'.codex/sessions/rollout-test-software-original.jsonl'
    journal.write_text(json.dumps({'type':'turn_context','payload':{'model':'software-model'}}))
    native_review_home('software-original',journal)
    previous_file=tmp_path/'previous.json';basis_file=tmp_path/'basis.json'
    if previous is not None:
        previous_file.write_bytes(previous);basis_file.write_text(json.dumps(basis))
    calls=[];actual_run=handoff.subprocess.run
    def run(command,**kwargs):
        if command[0]!=handoff.NATIVE_CODEX:return actual_run(command,**kwargs)
        calls.append(command);kwargs['stdout'].write(b'session id: software-original\nsoftware subprocess only')
        if scenario=='native_failure':raise handoff.subprocess.CalledProcessError(1,command)
        rows=[dict(type='turn_context',payload={'model':'software-model'})]+[dict(type='event_msg',payload=dict(type=kind,turn_id=str(number)))
            for number in range(1+int(previous is not None)) for kind in ('task_started','task_complete')]
        journal.write_text('\n'.join(json.dumps(v) for v in rows))
    monkeypatch.setattr(handoff.subprocess,'run',run)
    def launch(suffix):
        argv=['handoff','launch','--materials',str(tmp_path),'--packet',str(packet_file),
            '--task-id',task,'--input',str(tmp_path/('input-'+suffix)),
            '--log',str(tmp_path/('log-'+suffix))]
        if previous is not None:
            argv+=['--previous-report',str(previous_file),'--revision-basis',str(basis_file),
                '--session-journal',str(journal)]
        monkeypatch.setattr(sys,'argv',argv);handoff.main()
    if scenario in ('original','followup','native_failure'):
        if scenario=='native_failure':
            with pytest.raises(handoff.subprocess.CalledProcessError):launch('first')
        else:launch('first')
        assert len(calls)==1
        files=[p for p in claims.iterdir() if not p.name.endswith('.completed.json')];assert len(files)==1
        assert files[0].stat().st_mode & 0o777==0o600
        value=json.loads(files[0].read_text());assert value['task_id']==task
        if scenario=='native_failure':
            assert not files[0].with_suffix('.completed.json').exists()
        else:
            assert files[0].with_suffix('.completed.json').stat().st_mode & 0o777==0o600
            handoff.require_launch(packet,task,int(previous is not None),b'actual software prompt','software-original',journal,journal.read_bytes())
        assert value['actual_input_sha256']==hashlib.sha256(b'actual software prompt').hexdigest()
        with pytest.raises(FileExistsError):
            launch('different-output-names')
        assert len(calls)==1
        assert len(list(claims.iterdir()))==(1 if scenario=='native_failure' else 2)
    else:
        with pytest.raises(ValueError,match='registered_pending_slot_required|registered_basis_changed'):
            launch('rejected')
        assert not calls and list(claims.iterdir())==[]
    assert database.read_bytes()==before


@pytest.mark.parametrize('changed',['account_changed','account_missing','account_override','account_public','client_changed','calendar_year','calendar_month','calendar_day','index_database','index_wal','index_shm','index_journal','cwd_missing','cwd_file','cwd_inaccessible','cwd_redirected','native_day_readonly','native_index_readonly','native_midnight_day_readonly','native_calendar_file','native_index_directory','native_day_unlistable','hardlink_database','hardlink_wal','hardlink_shm','hardlink_journal'] + [f'companion_{suffix}_{fault}' for suffix in ('wal','shm','journal') for fault in ('directory','readonly','writeonly')])
def test_host_launch_rejects_changed_account_or_redirected_calendar_before_claim(tmp_path,native_review_home,monkeypatch,changed):
    import sys
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    sessions=tmp_path/'.codex/sessions';sessions.mkdir(mode=0o700)
    if changed.startswith('cwd_'):
        from pathlib import Path
        cwd=Path(handoff.REVIEW_CWD)
        if changed in {'cwd_missing','cwd_file','cwd_redirected'}:cwd.rmdir()
        if changed=='cwd_file':cwd.write_text('not a directory')
        if changed=='cwd_inaccessible':
            cwd.chmod(0o600)
            if handoff.os.access(cwd,handoff.os.X_OK):pytest.skip('test user bypasses directory search denial')
        if changed=='cwd_redirected':
            outside=tmp_path/'other-cwd';outside.mkdir();cwd.symlink_to(outside,target_is_directory=True)
    if changed=='native_midnight_day_readonly':
        from datetime import datetime, timezone
        instant=datetime(2026,11,15,23,4,tzinfo=timezone.utc)
        monkeypatch.setattr(handoff,'datetime',SimpleNamespace(now=lambda tz:instant.astimezone(tz)))
        (sessions/'2026/11/15').mkdir(parents=True,mode=0o700)
    if changed in {'native_day_readonly','native_midnight_day_readonly','native_calendar_file','native_day_unlistable'}:
        day=sessions/handoff.datetime.now(handoff.ZoneInfo('Europe/Berlin')).strftime('%Y/%m/%d')
        if changed=='native_calendar_file':day.parent.mkdir(parents=True);day.write_text('not a directory')
        else:
            day.mkdir(parents=True);day.chmod(0o300 if changed=='native_day_unlistable' else 0o500)
            denied_mode=handoff.os.R_OK if changed=='native_day_unlistable' else handoff.os.W_OK
            if handoff.os.access(day,denied_mode):
                day.chmod(0o700)
                pytest.skip('test user bypasses directory mode denial')
    if changed=='native_index_readonly':
        index=tmp_path/'.codex/state_5.sqlite';index.chmod(0o400)
        if handoff.os.access(index,handoff.os.W_OK):pytest.skip('test user bypasses index write denial')
    if changed=='native_index_directory':
        index=tmp_path/'.codex/state_5.sqlite';index.unlink();index.mkdir()
    if changed.startswith('companion_'):
        _,suffix,fault=changed.split('_')
        companion=tmp_path/'.codex'/('state_5.sqlite-'+suffix)
        if fault=='directory':companion.mkdir()
        else:
            companion.write_bytes(b'software sqlite companion')
            companion.chmod(0o400 if fault=='readonly' else 0o200)
            denied_mode=handoff.os.W_OK if fault=='readonly' else handoff.os.R_OK
            if handoff.os.access(companion,denied_mode):pytest.skip('test user bypasses companion mode denial')
    if changed.startswith('hardlink_'):
        suffix={'hardlink_database':'','hardlink_wal':'-wal','hardlink_shm':'-shm','hardlink_journal':'-journal'}[changed]
        index=tmp_path/'.codex'/('state_5.sqlite'+suffix);index.unlink(missing_ok=True)
        outside_link=tmp_path/'outside-linked-index';outside_link.write_bytes(b'unchanged linked software index')
        handoff.os.link(outside_link,index)
        assert index.stat().st_nlink==2
    if changed.startswith('index_'):
        suffix={'index_database':'','index_wal':'-wal','index_shm':'-shm','index_journal':'-journal'}[changed]
        index=tmp_path/'.codex'/('state_5.sqlite'+suffix);index.unlink(missing_ok=True)
        outside_index=tmp_path/'outside-index';outside_index.write_bytes(b'unchanged external software index')
        index.symlink_to(outside_index)
    if changed=='account_public':(tmp_path/'.codex').chmod(0o755)
    if changed=='client_changed':
        actual_output=handoff.subprocess.check_output
        monkeypatch.setattr(handoff.subprocess,'check_output',lambda command,**kwargs:'codex-cli changed' if command==[handoff.NATIVE_CODEX,'--version'] else actual_output(command,**kwargs))
    if changed=='account_changed':(tmp_path/'.codex/AGENTS.md').write_text('changed rules')
    if changed=='account_missing':(tmp_path/'.codex/AGENTS.md').unlink()
    if changed=='account_override':(tmp_path/'.codex/AGENTS.override.md').write_text('different rules')
    if changed.startswith('calendar_'):
        depth={'calendar_year':0,'calendar_month':1,'calendar_day':2}[changed]
        parts=['2026','11','15'];directory=sessions
        for part in parts[:depth]:directory/=part;directory.mkdir()
        outside=tmp_path/'shared';outside.mkdir(mode=0o755)
        (directory/parts[depth]).symlink_to(outside,target_is_directory=True)
    packet=tmp_path/'packet.json';packet.write_text('{}');output=tmp_path/'input.txt';log=tmp_path/'launch.log'
    monkeypatch.setattr(handoff,'prepare',lambda *args,**kwargs:b'software only')
    claims=[];monkeypatch.setattr(handoff,'claim_review',lambda *args:claims.append(args))
    calls=[];actual_run=handoff.subprocess.run
    def run(command,**kwargs):
        if command[0]!=handoff.NATIVE_CODEX:return actual_run(command,**kwargs)
        calls.append(command)
    monkeypatch.setattr(handoff.subprocess,'run',run)
    monkeypatch.setattr(sys,'argv',['handoff','launch','--materials',str(tmp_path),'--packet',str(packet),
        '--task-id','software','--input',str(output),'--log',str(log)])
    with pytest.raises((ValueError,PermissionError),match='account_rules_changed|native_calendar_link|native_client_changed|private_sessions_required|native_index_link|working_directory_unavailable|native_storage_unwritable|native_storage_type'):
        handoff.main()
    assert not claims and not calls and not output.exists() and not log.exists()
    if changed.startswith('index_'):assert outside_index.read_bytes()==b'unchanged external software index'
    if changed.startswith('hardlink_'):assert outside_link.read_bytes()==b'unchanged linked software index'
    if changed=='native_day_unlistable':day.chmod(0o700)  # Restore only this temporary test directory.


@pytest.mark.parametrize('log_content,original',[(b'no startup identity',''),
    (b'session id: one\nsession id: two\n',''),(b'session id: other-session\n','original-session')])
def test_host_launch_missing_or_wrong_completion_preserves_claim(tmp_path,log_content,original):
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    claim=tmp_path/'claim.json';claim.write_text('{"software_claim":true}')
    before=claim.read_bytes();log=tmp_path/'native.log';log.write_bytes(log_content)
    with pytest.raises(ValueError,match='launch_session_missing_or_changed'):
        handoff.finish_launch(claim,log,original or None)
    assert claim.read_bytes()==before and not claim.with_suffix('.completed.json').exists()


@pytest.mark.parametrize('changed',[None,'relocated','archived','duplicate','missing_index','indexed_elsewhere'])
def test_host_launch_native_index_is_readonly_and_unambiguous(tmp_path,native_review_home,changed):
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    sessions=tmp_path/'.codex/sessions';sessions.mkdir(mode=0o700)
    if changed=='relocated':
        sessions.rmdir();target=tmp_path/'relocated';target.mkdir(mode=0o700);sessions.symlink_to(target,target_is_directory=True);sessions=target
    journal=sessions/'rollout-probe-software-session.jsonl';journal.write_text('software native log')
    if changed!='missing_index':
        native_review_home('software-session',journal if changed!='indexed_elsewhere' else sessions/'other.jsonl',int(changed=='archived'))
    if changed=='duplicate':(sessions/'rollout-snapshot-software-session.jsonl').write_bytes(journal.read_bytes())
    database=tmp_path/'.codex/state_5.sqlite';before=database.read_bytes()
    if changed not in (None,'relocated'):
        with pytest.raises(ValueError,match='active_journal'):handoff.native_journal('software-session')
    else:assert handoff.native_journal('software-session')==journal
    assert database.read_bytes()==before
