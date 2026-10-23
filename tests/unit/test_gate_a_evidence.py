"""Offline real-file audit tests; no model, Docker, or semantic acceptance."""
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import CatalogSource, digest
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from ada.tools.readiness import ReadinessTools
from eval.gate_a_evidence import audit_run, EvidenceAuditError, CODE_FILES, REVIEW_CODE_FILES
from testbed.manufacturing.prepare import prepare
from tests.integration.test_gate_a_route import Scripted
from tests.unit.test_gate_a import view


@pytest.fixture
def make_run(tmp_path):
    def build(*, extra_condition=False, stop_early=False, duplicate_sources=False, independent_review=False,
              premature_prepare=False):
        prepare(tmp_path / 'environment')
        source = CatalogSource(tmp_path / 'environment')
        sandbox = tmp_path / 'sandbox'
        sandbox.mkdir()
        attempt = 'a' * 32
        output = sandbox / attempt / 'output'

        class Runner:
            def run_tabular(self, *args):
                output.mkdir(parents=True)
                view(source, output / 'view.tsv')
                (output / 'boundary.txt').write_text('OFFLINE_TEST_DOUBLE')
                (output / 'mapping.tsv').write_text('OFFLINE_TEST_DOUBLE')
                return SimpleNamespace(attempt_id=attempt, output_dir=output, exit_code=0, timed_out=False)

        scripted = Scripted(source)

        class Model:
            def propose(self, envelope, *args):
                if stop_early:
                    return json.dumps({'tool': 'finish', 'parameters': {'reason': 'offline early stop'},
                                       'reason': 'offline early stop', 'evidence_ids': []}), {'offline': True}
                if premature_prepare:
                    request_id, requirement_id = args
                    prefix, number = request_id.rsplit(':', 1)
                    number = int(number)
                    if number == 9:
                        return json.dumps({'tool': 'prepare_view', 'parameters': {'plan_id': 'unapproved'},
                            'reason': 'Test denied proposal before approval', 'evidence_ids': []}), {'offline': True}
                    if number > 9:
                        args = (prefix + ':' + str(number - 1), requirement_id)
                raw, usage = scripted.propose(envelope, *args)
                action = json.loads(raw)
                if extra_condition and action['tool'] in {'draft_requirements', 'refine_requirements'}:
                    action['parameters']['requirements'][0]['acceptance'].append(
                        'An additional free-text condition has no executable data check.')
                if duplicate_sources and action['tool'] == 'align_plan':
                    action['parameters']['data_sources'].append(action['parameters']['data_sources'][0])
                return json.dumps(action), usage

        import ada
        root = Path(ada.__file__).resolve().parent.parent
        manifest = {'commit': 'c' * 40,
                    'code': {'src/' + name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in CODE_FILES},
                    'source_manifest': source.manifest,
                    'specification_sha256': digest(source.specification),
                    'conditions_sha256': digest(source.conditions),
                    'validation_scope': {'deep_clause_ids': ['S1', 'S2'], 'authority': 'explicit test fixture'},
                    'execute_approved_plan': True}
        if independent_review:
            manifest['independent_acceptance_required'] = True
            manifest['code'].update({'src/' + name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                                     for name in REVIEW_CODE_FILES})
        approved = {'source_version': source.version, 'validation_scope': manifest['validation_scope'],
                    **{name + '_sha256': digest(getattr(source, name)) for name in ('specification', 'rules', 'conditions')}}
        store = ReadinessStore(tmp_path / 'runs')
        directory = store.directory
        try:
            run(source, Model(), ReadinessTools(source, Runner()), store, manifest, offline_owner=True)
            if independent_review:
                # Explicit test-only semantic authority; this fixture exercises
                # registration/order/bytes and does not qualify model quality.
                from ada.domain.acceptance_plan import acceptance_conditions, build_acceptance_candidate
                from ada.state.readiness_review import begin_review, complete_review, registered_acceptance_review
                state = store.load()
                mappings = [{'condition_id': item['condition_id'],
                             'check_ids': [check['id'] for check in source.conditions['checks']],
                             'basis_refs': ['S1', 'RULE-ID'], 'reason': 'Explicit test-only coverage fixture.'}
                            for item in acceptance_conditions(state['requirements'])]
                candidate = build_acceptance_candidate(source, state['requirements'], state['plan'], mappings)
                begin_review(source, store, candidate, 'offline-test-review')
                receipt = json.dumps({'task_id': 'offline-test-review',
                    'candidate_sha256': digest(candidate), 'reviewer_kind': 'independent_semantic_review',
                    'decision': 'PASS', 'findings': []}).encode()
                complete_review(source, store, 'offline-test-review', receipt,
                                expected_report_sha256=hashlib.sha256(receipt).hexdigest())
                run(source, Model(), ReadinessTools(source, Runner()), store, manifest,
                    offline_owner=True, acceptance_review=registered_acceptance_review)
        finally:
            store.close()
        return SimpleNamespace(source=source, sandbox=sandbox, directory=directory, approved=approved,
                               database=directory / 'state.sqlite', view=output / 'view.tsv')
    return build


def audit(case):
    return audit_run(case.directory, case.source, case.sandbox, approved_environment=case.approved)


def test_denied_prepare_proposal_does_not_block_later_reviewed_execution(make_run):
    case = make_run(independent_review=True, premature_prepare=True)
    result = audit(case)
    assert result['formal_outcome'] == 'FIXED' and result['deep_scope_ready']


@pytest.mark.parametrize('following,retained', [
    ([], True),
    ([('gate', {'allowed': False})], False),
    ([('gate', {'allowed': False}), ('gate', {'allowed': True})], True),
    ([('gate', {'allowed': False}), ('execution', {'success': False})], True),
])
def test_preparation_order_only_excludes_denied_unexecuted_actions(following, retained):
    from ada.state.readiness_review import preparation_actions
    action = {'id': 'proposal', 'kind': 'action', 'payload': {'tool': 'prepare_view'}}
    events = [action] + [{'kind': kind, 'payload': dict(payload, action_id='proposal')}
                         for kind, payload in following]
    assert bool(preparation_actions(events)) is retained


def mutate(case, update):
    with sqlite3.connect(case.database) as connection:
        state = json.loads(connection.execute('SELECT body FROM checkpoint WHERE singleton=1').fetchone()[0])
        update(state, connection)
        connection.execute('UPDATE checkpoint SET body=? WHERE singleton=1', (json.dumps(state),))


def test_rechecks_actual_files_without_mutating_run_or_signing_pass(make_run):
    case = make_run()
    db_before = case.database.read_bytes()
    source_before = {name: (case.source.root / name).read_bytes() for name in case.source.manifest['files']}
    artifact_before = case.view.read_bytes()
    result = audit(case)
    assert result['historical_comparison'] == {'before': 'MATCH', 'after': 'MATCH'}
    assert result['actual_recheck']['before']['passed'] is False
    assert result['actual_recheck']['after']['passed'] is True
    assert result['formal_outcome'] == 'INCOMPLETE'
    assert result['semantic_coverage'] == 'UNVERIFIED' and not result['whole_target_ready']
    assert result['event_links']['artifact_evidence'] and result['event_links']['acceptance_evidence']
    assert result['conditions'] and all(c['candidate_bindings'] for c in result['conditions'])
    assert all(c['semantic_coverage'] == 'UNVERIFIED' and c['formal_outcome'] is None for c in result['conditions'])
    assert case.database.read_bytes() == db_before and case.view.read_bytes() == artifact_before
    assert source_before == {name: (case.source.root / name).read_bytes() for name in source_before}


def test_added_unchecked_condition_never_becomes_formal_pass(make_run):
    case = make_run(extra_condition=True)
    result = audit(case)
    assert result['actual_recheck']['after']['passed']
    added = [c for c in result['conditions'] if 'additional free-text' in c['exact_text']]
    assert len(added) == 1 and added[0]['semantic_coverage'] == 'UNVERIFIED'
    assert added[0]['formal_outcome'] is None and result['formal_outcome'] == 'INCOMPLETE'


def test_registered_coverage_and_actual_bytes_yield_deep_scope_fixed(make_run):
    case = make_run(independent_review=True)
    result = audit(case)
    assert result['formal_outcome'] == 'FIXED' and result['deep_scope_ready']
    assert result['semantic_coverage'] == 'REVIEWED' and not result['whole_target_ready']
    assert result['historical_comparison'] == {'before': 'MATCH', 'after': 'MATCH'}
    assert result['conditions'] and all(item['formal_outcome'] in {'PASS', 'FIXED'}
                                        for item in result['conditions'])


@pytest.mark.parametrize('attack', ['missing_registry', 'changed_report', 'late_review', 'changed_candidate'])
def test_review_selfclaim_or_unbound_history_cannot_pass(make_run, attack):
    case = make_run(independent_review=True)
    with sqlite3.connect(case.database) as connection:
        if attack == 'missing_registry':
            connection.execute("DELETE FROM events WHERE kind='independent_review_registered'")
        elif attack == 'late_review':
            sequence = connection.execute('SELECT MAX(rowid) FROM events').fetchone()[0] + 1
            connection.execute("UPDATE events SET rowid=? WHERE kind='independent_review_started'", (sequence,))
        else:
            kind = 'independent_review_registered' if attack == 'changed_report' else 'independent_review_started'
            payload = json.loads(connection.execute('SELECT payload FROM events WHERE kind=?', (kind,)).fetchone()[0])
            if attack == 'changed_report':
                payload['report_text'] += ' '
            else:
                payload['candidate']['conditions'][0]['reason'] = 'changed after review'
            connection.execute('UPDATE events SET payload=? WHERE kind=?', (json.dumps(payload), kind))
    with pytest.raises(EvidenceAuditError, match='acceptance_review_'):
        audit(case)


def test_runtime_normalized_duplicate_source_parameters_remain_auditable(make_run):
    case = make_run(duplicate_sources=True)
    # The real workflow, gate and tools produce these records from a duplicated
    # model parameter; the test does not rewrite historical events afterward.
    with sqlite3.connect(case.database.as_uri() + '?mode=ro', uri=True) as connection:
        action = next(json.loads(body) for (body,) in connection.execute(
            "SELECT payload FROM events WHERE kind='action'") if json.loads(body)['tool'] == 'align_plan')
        plan = json.loads(connection.execute("SELECT payload FROM events WHERE kind='plan'").fetchone()[0])
    sources = action['parameters']['data_sources']
    assert len(sources) > len(set(sources))
    assert plan['data_sources'] == sorted(set(sources))
    result = audit(case)
    assert result['historical_comparison'] == {'before': 'MATCH', 'after': 'MATCH'}
    assert result['actual_recheck']['after']['passed'] is True
    assert result['formal_outcome'] == 'INCOMPLETE'


def test_empty_failed_run_reports_missing_without_backfilling_acceptance(make_run):
    result = audit(make_run(stop_early=True))
    assert result['requirements'] == [] and result['conditions'] == []
    assert {'requirements_empty', 'artifact_absent', 'historical_before_absent', 'historical_after_absent'} <= set(result['missing'])
    assert result['actual_recheck']['before'] and result['actual_recheck']['after'] is None
    assert result['historical_comparison'] == {'before': 'UNVERIFIED', 'after': 'UNVERIFIED'}
    assert not result['whole_target_ready'] and result['formal_outcome'] == 'INCOMPLETE'


def test_requirement_text_change_with_unchanged_version_is_rejected(make_run):
    case = make_run()
    mutate(case, lambda state, db: state['requirements'][0]['acceptance'].append('silently changed'))
    with pytest.raises(EvidenceAuditError, match='requirement_version_mismatch'):
        audit(case)


@pytest.mark.parametrize('field', ['plan', 'approval'])
def test_wrong_requirement_versions_in_plan_or_approval_rejected(make_run, field):
    case = make_run()
    def update(state, db):
        state[field]['requirement_versions']['R1'] = 'wrong'
        if field == 'plan':
            state[field]['id'] = digest({k: v for k, v in state[field].items() if k != 'id'})
        db.execute('UPDATE events SET payload=? WHERE kind=?', (json.dumps(state[field]), field))
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match=field + '_version_mismatch'):
        audit(case)


def test_another_source_cannot_be_spliced_into_run(make_run, tmp_path):
    case = make_run()
    prepare(tmp_path / 'other-environment', variant='missing')
    other = CatalogSource(tmp_path / 'other-environment')
    # Even an explicit test authority for the other environment cannot change
    # which source version this run actually recorded.
    approval = dict(case.approved, source_version=other.version)
    with pytest.raises(EvidenceAuditError, match='run_environment_mismatch'):
        audit_run(case.directory, other, case.sandbox, approved_environment=approval)


def test_same_bytes_from_another_attempt_are_not_this_runs_artifact(make_run):
    case = make_run()
    other = case.sandbox / ('b' * 32) / 'output' / 'view.tsv'
    other.parent.mkdir(parents=True)
    other.write_bytes(case.view.read_bytes())
    def update(state, db):
        state['artifact']['view_path'] = str(other)
        state['artifact']['attempt_id'] = 'b' * 32
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match='prepare_view_evidence_mismatch'):
        audit(case)


def test_changed_artifact_is_rechecked_against_history(make_run):
    case = make_run()
    case.view.write_text(case.view.read_text().replace('MATCHED', 'UNMATCHED', 1))
    with pytest.raises(EvidenceAuditError, match='historical_after_mismatch'):
        audit(case)


@pytest.mark.parametrize('attack', ['outside', 'symlink', 'parent_symlink'])
def test_artifact_paths_are_confined_and_symlink_free(make_run, tmp_path, attack):
    case = make_run()
    if attack == 'outside':
        outside = tmp_path / 'outside.tsv'
        outside.write_bytes(case.view.read_bytes())
        mutate(case, lambda state, db: state['artifact'].update(view_path=str(outside)))
    elif attack == 'symlink':
        saved = case.view.with_name('saved.tsv')
        case.view.rename(saved)
        case.view.symlink_to(saved)
    else:
        saved = case.view.parent.with_name('saved-output')
        case.view.parent.rename(saved)
        case.view.parent.symlink_to(saved, target_is_directory=True)
    with pytest.raises(EvidenceAuditError, match='path_outside_root|symlink_denied'):
        audit(case)


def test_active_lock_is_rejected_even_if_checkpoint_says_done(make_run):
    case = make_run()
    with (case.directory / 'run.lock').open('rb') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with pytest.raises(EvidenceAuditError, match='run_active'):
                audit(case)
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def test_nonterminal_checkpoint_is_rejected_without_live_process(make_run):
    case = make_run()
    mutate(case, lambda state, db: state.update(done=False))
    with pytest.raises(EvidenceAuditError, match='run_not_terminal'):
        audit(case)


def test_events_from_other_run_are_rejected(make_run):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        connection.execute('UPDATE events SET run_id=? WHERE kind=?', ('d' * 32, 'acceptance'))
    with pytest.raises(EvidenceAuditError, match='event_run_mismatch'):
        audit(case)


def test_checkpoint_manifest_must_match_event(make_run):
    case = make_run()
    mutate(case, lambda state, db: state['manifest'].update(commit='d' * 40))
    with pytest.raises(EvidenceAuditError, match='manifest_event_mismatch'):
        audit(case)


def test_artifact_execution_must_have_matching_allowed_gate(make_run):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        row = connection.execute("SELECT id,payload FROM events WHERE kind='execution' ORDER BY rowid").fetchall()
        execution = next(json.loads(body) for _, body in row if json.loads(body)['tool'] == 'prepare_view')
        gate = json.loads(connection.execute('SELECT payload FROM events WHERE id=?', (execution['gate_id'],)).fetchone()[0])
        gate['allowed'] = False
        connection.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(gate), execution['gate_id']))
    with pytest.raises(EvidenceAuditError, match='prepare_view_action_link_mismatch'):
        audit(case)


@pytest.mark.parametrize('kind,reason', [
    ('approval', 'align_plan_result_order_mismatch'),
    ('manifest', 'initialization_event_order_mismatch'),
    ('use_case', 'initialization_event_order_mismatch'),
    ('requirement', 'plan_requirement_order_mismatch'),
    ('before_acceptance', 'plan_requirement_order_mismatch'),
])
def test_posthoc_prerequisite_events_are_rejected(make_run, kind, reason):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        latest = connection.execute('SELECT max(rowid) FROM events').fetchone()[0]
        rowid = connection.execute('SELECT max(rowid) FROM events WHERE kind=?', (kind,)).fetchone()[0]
        connection.execute('UPDATE events SET rowid=? WHERE rowid=?', (latest + 1, rowid))
    with pytest.raises(EvidenceAuditError, match=reason):
        audit(case)


def test_approval_must_follow_its_recorded_plan(make_run):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        plan = connection.execute("SELECT rowid FROM events WHERE kind='plan'").fetchone()[0]
        approval = connection.execute("SELECT rowid FROM events WHERE kind='approval'").fetchone()[0]
        spare = connection.execute('SELECT max(rowid)+1 FROM events').fetchone()[0]
        connection.execute('UPDATE events SET rowid=? WHERE rowid=?', (spare, plan))
        connection.execute('UPDATE events SET rowid=? WHERE rowid=?', (plan, approval))
        connection.execute('UPDATE events SET rowid=? WHERE rowid=?', (approval, spare))
    with pytest.raises(EvidenceAuditError, match='approval_plan_order_mismatch'):
        audit(case)


def test_historical_acceptance_cannot_precede_the_prepared_artifact(make_run):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        # Leave every action/gate/execution/evidence chain intact, but move the
        # standalone acceptance result before preparation. Matching payloads
        # and fresh checks must not validate this impossible historical order.
        for (rowid,) in connection.execute('SELECT rowid FROM events ORDER BY rowid DESC').fetchall():
            connection.execute('UPDATE events SET rowid=? WHERE rowid=?', (rowid * 10, rowid))
        prepare = next(rowid for rowid, payload in connection.execute(
            "SELECT rowid,payload FROM events WHERE kind='action'")
            if json.loads(payload)['tool'] == 'prepare_view')
        connection.execute("UPDATE events SET rowid=? WHERE kind='acceptance'", (prepare - 1,))
    with pytest.raises(EvidenceAuditError, match='accept_requirements_result_order_mismatch'):
        audit(case)


def test_plan_cannot_use_evidence_recorded_after_it(make_run):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        plan = json.loads(connection.execute("SELECT payload FROM events WHERE kind='plan'").fetchone()[0])
        spare = connection.execute('SELECT max(rowid)+1 FROM events').fetchone()[0]
        connection.execute('UPDATE events SET rowid=? WHERE id=?', (spare, plan['evidence_ids'][-1]))
    with pytest.raises(EvidenceAuditError, match='plan_basis_order_mismatch'):
        audit(case)


def test_validator_version_change_rejected(make_run):
    case = make_run()
    def update(state, db):
        state['manifest']['code']['src/ada/tools/validation/readiness.py'] = 'changed'
        db.execute("UPDATE events SET payload=? WHERE kind='manifest'", (json.dumps(state['manifest']),))
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match='validator_or_contract_code_changed'):
        audit(case)


def test_fabricated_historical_pass_is_rejected_by_actual_recheck(make_run):
    case = make_run()
    def update(state, db):
        state['before']['passed'] = True
        db.execute("UPDATE events SET payload=? WHERE kind='before_acceptance'", (json.dumps(state['before']),))
        # Keep the forged historical copies mutually consistent so the fresh
        # data check, rather than an earlier linkage check, must reject them.
        for item in state['evidence']:
            if item['tool'] == 'align_plan':
                item['observation']['before'] = state['before']
                row = db.execute('SELECT payload FROM events WHERE id=?', (item['id'],)).fetchone()
                payload = json.loads(row[0])
                payload['observation'] = item['observation']
                db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(payload), item['id']))
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match='historical_before_mismatch'):
        audit(case)


@pytest.mark.parametrize('attack,reason', [
    ('failed_execution', 'align_plan_execution_missing'),
    ('denied_gate', 'align_plan_action_link_mismatch'),
    ('missing_evidence', 'align_plan_evidence_missing'),
    ('missing_checkpoint_observation', 'align_plan_checkpoint_mismatch'),
    ('deny_with_approval', 'align_plan_approval_mismatch'),
    ('wrong_actor', 'align_plan_observation_mismatch'),
    ('wrong_scope', 'align_plan_observation_mismatch'),
    ('unknown_document', 'align_plan_observation_mismatch'),
    ('wrong_plan', 'align_plan_observation_mismatch'),
    ('wrong_action_binding', 'align_plan_action_mismatch'),
])
def test_approval_requires_its_successful_consistent_alignment_chain(make_run, attack, reason):
    case = make_run()
    def update(state, db):
        event_id, payload = next((identity, json.loads(body)) for identity, body in db.execute(
            "SELECT id,payload FROM events WHERE kind='evidence'") if json.loads(body)['tool'] == 'align_plan')
        execution_id = payload['execution_id']
        execution = json.loads(db.execute('SELECT payload FROM events WHERE id=?', (execution_id,)).fetchone()[0])
        if attack == 'failed_execution':
            execution['success'] = False
            db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(execution), execution_id))
        elif attack == 'denied_gate':
            gate_id = execution['gate_id']
            gate = json.loads(db.execute('SELECT payload FROM events WHERE id=?', (gate_id,)).fetchone()[0])
            gate['allowed'] = False
            db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(gate), gate_id))
        elif attack == 'missing_evidence':
            db.execute('DELETE FROM events WHERE id=?', (event_id,))
        elif attack == 'missing_checkpoint_observation':
            state['evidence'] = [item for item in state['evidence'] if item['id'] != event_id]
        elif attack == 'wrong_action_binding':
            action_id = execution['action_id']
            action = json.loads(db.execute('SELECT payload FROM events WHERE id=?', (action_id,)).fetchone()[0])
            action['parameters']['bindings']['R1'] = []
            db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(action), action_id))
        else:
            field, value = {
                'deny_with_approval': ('decision', 'deny'),
                'wrong_actor': ('actor', 'another-actor'),
                'wrong_scope': ('scope', 'business-scheduling'),
                'unknown_document': ('document_ids', ['invented']),
                'wrong_plan': ('plan_id', 'another-plan'),
            }[attack]
            payload['observation'][field] = value
            next(item for item in state['evidence'] if item['id'] == event_id)['observation'] = payload['observation']
            db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(payload), event_id))
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match=reason):
        audit(case)


@pytest.mark.parametrize('layer,reason', [
    ('event', 'acceptance_event_mismatch'),
    ('checkpoint', 'acceptance_event_mismatch'),
    ('evidence', 'accept_requirements_evidence_mismatch'),
    ('all', 'historical_after_mismatch'),
])
@pytest.mark.parametrize('value_change', ['boolean_to_integer', 'integer_to_float'])
def test_json_type_changes_cannot_match_historical_or_actual_acceptance(make_run, layer, reason, value_change):
    case = make_run()
    def change(result):
        if value_change == 'boolean_to_integer':
            assert result['passed'] is True
            result['passed'] = 1
        else:
            observations = result['checks'][0]['observations']
            assert type(observations['rows']) is int
            observations['rows'] = float(observations['rows'])
    def update(state, db):
        if layer in {'checkpoint', 'all'}:
            change(state['acceptance'])
        if layer in {'event', 'all'}:
            identity, body = db.execute("SELECT id,payload FROM events WHERE kind='acceptance'").fetchone()
            payload = json.loads(body)
            change(payload)
            db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(payload), identity))
        if layer in {'evidence', 'all'}:
            identity, payload = next((identity, json.loads(body)) for identity, body in db.execute(
                "SELECT id,payload FROM events WHERE kind='evidence'") if json.loads(body)['tool'] == 'accept_requirements')
            change(payload['observation'])
            db.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(payload), identity))
            if layer == 'all':
                next(item for item in state['evidence'] if item['id'] == identity)['observation'] = payload['observation']
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match=reason):
        audit(case)


def test_conditions_version_change_is_rejected(make_run):
    case = make_run()
    def update(state, db):
        state['manifest']['conditions_sha256'] = 'another-version'
        db.execute("UPDATE events SET payload=? WHERE kind='manifest'", (json.dumps(state['manifest']),))
    mutate(case, update)
    with pytest.raises(EvidenceAuditError, match='run_environment_mismatch'):
        audit(case)


def test_wal_mode_is_rejected_without_creating_sidecars(make_run):
    case = make_run()
    with sqlite3.connect(case.database) as connection:
        assert connection.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
    connection.close()
    before = {p.name for p in case.directory.iterdir()}
    with pytest.raises(EvidenceAuditError, match='unsupported_sqlite_journal_mode'):
        audit(case)
    assert {p.name for p in case.directory.iterdir()} == before


def test_cli_output_is_exclusive_and_uses_approved_environment(make_run, tmp_path, monkeypatch):
    from eval.gate_a_evidence import main
    import ada.cli_gate_a as cli
    case = make_run()
    # The core uses explicit fixture approval. Only this test replaces the CLI's
    # production authority; the public command has no authority override flag.
    monkeypatch.setattr(cli, 'APPROVED_ENVIRONMENT', case.source.version)
    monkeypatch.setattr(cli, 'APPROVED_COMPONENTS', {k: digest(getattr(case.source, k)) for k in ('specification', 'rules', 'conditions')})
    monkeypatch.setattr(cli, 'APPROVED_VALIDATION_SCOPE', case.approved['validation_scope'])
    destination = tmp_path / 'audit.json'
    args = ['--run-directory', str(case.directory), '--environment', str(case.source.root),
            '--sandbox-root', str(case.sandbox), '--output', str(destination)]
    assert main(args) == 0
    old = destination.read_bytes()
    with pytest.raises(FileExistsError):
        main(args)
    assert destination.read_bytes() == old
