"""Synthetic, settled-response provenance tests; no provider or real run access."""
import copy
import fcntl
import json
from pathlib import Path
import sqlite3

import pytest

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.agent.readiness import run
from ada.cli_gate_a import APPROVED_VALIDATION_SCOPE, PLAN_V20 as PLAN
from ada.state.control import Reservation
from ada.state.readiness_seed import CandidateSeedError, load_candidate_seed
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools
from testbed.manufacturing.prepare import prepare


class SettledFixtureModel:
    """Deterministic model double, settled only in a temporary shared ledger."""
    def __init__(self, source, ledger, *, refine=True, queries=True, rejected=False, stop_before_discovery=False):
        self.source, self.ledger = source, ledger
        self.refine, self.queries, self.rejected = refine, queries, rejected
        self.stop_before_discovery = stop_before_discovery
        self.bodies = {}

    def propose(self, envelope, request_id, requirement_id):
        s = envelope['state']
        refs = [e['id'] for e in s['known_evidence']][-1:]
        if s['phase'] == 'requirement_analysis':
            tool = 'analyze_requirements'
            p = {'analyses': [{'clause_id': c['id'], 'decisions_or_actions': ['Test decision'],
                'necessary_inputs': ['Observable input for ' + c['id']], 'draft_gaps': [], 'unsupported_assumptions': []}
                for c in self.source.specification['clauses']]}
        elif s['phase'] in {'requirements', 'requirement_review'}:
            clause = (s['current_clause'] or s['review_clause'])['id']
            body = {'id': 'R-' + clause, 'capability': 'Test capability', 'description': 'Test input condition',
                'entities': ['Business record'], 'information': ['Observable input for ' + clause],
                'relationships': ['Record identity'], 'freshness': 'Confirm recorded observation time',
                'source_conditions': ['Authorized observed source'], 'dependencies': [],
                'acceptance': ['External data check required'], 'criticality': 'critical',
                'alternative': 'Unverified until evidence exists', 'specification_refs': [clause],
                'coverage': 'deep' if clause in APPROVED_VALIDATION_SCOPE['deep_clause_ids'] else 'not_evaluated'}
            self.bodies[body['id']] = copy.deepcopy(body)
            if s['analysis_reference_mode'] == 'quote':
                links = [{'analysis_id': i['id'], 'requirement_id': body['id'], 'quote': body['information'][0]}
                         for i in s['analysis_items']]
            else:
                links = [{'analysis_id': i['id'], 'targets': [{'requirement_id': body['id'], 'field': 'information', 'index': 0}]}
                         for i in s['analysis_items']]
            p = {'requirements': [body], 'resolutions': links, 'exclusions': []}
            tool = 'draft_requirements' if s['phase'] == 'requirements' else 'review_requirements'
            if tool == 'review_requirements':
                p['condition_reviews'] = [self.note(body['id'], 'retained', refs)]
            if self.rejected and s['current_clause'] and s['current_clause']['id'] == 'S1' and not s.get('rejected_proposal'):
                p['requirements'][0]['information'] = []
        elif s['phase'] == 'discovery':
            if self.stop_before_discovery:
                from ada.adapters.cloud import ModelCallError
                raise ModelCallError('fixture_stopped_before_transport')
            tool, p = 'discover_sources', {}
        elif not self.queries:
            tool, p = 'finish', {'reason': 'Fixture stops before investigation'}
        else:
            known = {e['tool'] for e in s['known_evidence']}
            if 'inspect_source' not in known:
                tool, p = 'inspect_source', {'source': 'orders', 'where': {}}
            elif 'profile_source' not in known:
                tool, p = 'profile_source', {'source': 'orders', 'keys': ['id']}
            elif 'test_relationship' not in known:
                tool, p = 'test_relationship', {'source': 'orders', 'target': 'inventory', 'keys': ['id'], 'target_keys': ['id']}
            elif self.refine and 'read_requirement' not in known:
                tool, p = 'read_requirement', {'requirement_id': 'R-S3'}
            elif self.refine and s['requirements_review_required']:
                refs = [e['id'] for e in s['known_evidence'] if e['tool'] in {'inspect_source', 'read_requirement'}]
                values = [copy.deepcopy(self.bodies['R-' + c]) for c in ['S1', 'S2', 'S3']]
                values[-1]['description'] = 'Revised after full explicit read'
                tool, p = 'refine_requirements', {'requirements': values, 'resolutions': [], 'exclusions': [],
                    'condition_reviews': [self.note(r['id'], 'revised' if r['id'] == 'R-S3' else 'retained', refs) for r in values]}
            else:
                tool, p = 'finish', {'reason': 'Candidate fixture has no acceptance authority'}
        raw = json.dumps({'tool': tool, 'parameters': p, 'reason': 'Resolve a fixture input uncertainty', 'evidence_ids': refs})
        run_id = request_id.split(':')[0]
        self.ledger.reserve(request_id, run_id, requirement_id, 'ada', digest(envelope), Reservation(1, 1, 1))
        self.ledger.settle(request_id, {'input_tokens': 1, 'output_tokens': 1}, 1, raw)
        return raw, {'input_tokens': 1, 'output_tokens': 1, 'fixture': True}

    @staticmethod
    def note(rid, disposition, refs):
        return {'requirement_id': rid, 'challenge': 'Test necessity of observed input', 'disposition': disposition,
                'rationale': 'Synthetic structural fixture, never semantic acceptance', 'evidence_ids': refs}


def fixture(tmp_path, *, mode='field_pointer_v2', refine=True, queries=True, rejected=False, review=True, stop_before_discovery=False):
    prepare(tmp_path / 'source')
    source = CatalogSource(tmp_path / 'source')
    ledger = StageLedger(tmp_path / 'ledger', PLAN)
    store = ReadinessStore(tmp_path / 'runs')
    manifest = {'source_manifest': source.manifest, 'specification_sha256': digest(source.specification),
        'conditions_sha256': digest(source.conditions), 'validation_scope': APPROVED_VALIDATION_SCOPE,
        'clause_drafting': True, 'requirement_analysis': True, 'requirement_traceability': True,
        'clause_requirement_review': review, 'analysis_reference_mode': mode, 'plan': PLAN}
    ledger.register_run(store.run_id, manifest)
    model = SettledFixtureModel(source, ledger, refine=refine, queries=queries, rejected=rejected,
                               stop_before_discovery=stop_before_discovery)
    if not review:
        # This fixture skips pre-investigation self-review, not clause drafting.
        model.refine = False
    result = run(source, model, ReadinessTools(source, None), store, manifest, offline_owner=True)
    state = store.load()
    directory = store.directory
    assert state['done'] is True and not result['whole_target_ready']
    assert state['drafted_clause_ids'] == [c['id'] for c in source.specification['clauses']]
    store.close()
    return directory, source, ledger, state


def load(parent):
    return load_candidate_seed(*parent[:3], validation_scope=APPROVED_VALIDATION_SCOPE)


def change_state(directory, change):
    with sqlite3.connect(directory / 'state.sqlite') as db:
        value = json.loads(db.execute('SELECT body FROM checkpoint').fetchone()[0])
        change(value)
        db.execute('UPDATE checkpoint SET body=?', (json.dumps(value),))


def change_event(directory, kind, change, *, last=False):
    with sqlite3.connect(directory / 'state.sqlite') as db:
        row = db.execute('SELECT rowid,payload FROM events WHERE kind=? ORDER BY rowid ' + ('DESC' if last else 'ASC'), (kind,)).fetchone()
        payload = json.loads(row[1]); change(payload)
        db.execute('UPDATE events SET payload=? WHERE rowid=?', (json.dumps(payload), row[0]))


@pytest.mark.parametrize('mode', ['quote', 'field_pointer_v1', 'field_pointer_v2'])
def test_complete_candidates_replayed_from_settled_responses_without_writes(tmp_path, monkeypatch, mode):
    parent = fixture(tmp_path, mode=mode)
    directory, source, ledger, state = parent
    before = {(directory / 'state.sqlite'): (directory / 'state.sqlite').read_bytes(),
              (ledger.directory / 'gate-a-issue30.sqlite'): (ledger.directory / 'gate-a-issue30.sqlite').read_bytes()}
    for name in ('discover', 'inspect', 'profile', 'relationship'):
        monkeypatch.setattr(source, name, lambda *a: pytest.fail('loader must not repeat source queries'))
    seed = load(parent)
    assert set(seed) == {'lineage', 'requirements', 'analysis_items', 'analysis_resolution', 'queries'}
    assert seed['requirements'] == state['requirements']
    assert seed['analysis_resolution'] == state['analysis_resolution']
    assert seed['requirements'][2]['description'] == 'Revised after full explicit read'
    assert len(seed['requirements']) == 8 and len(seed['queries']) == 4
    assert seed['queries'][-1]['tool'] == 'test_relationship'
    assert set(seed['queries'][0]) == {'tool', 'parameters', 'observation_sha256', 'parent_action_id', 'parent_evidence_id', 'parent_request_id'}
    body = {k: v for k, v in seed.items() if k != 'lineage'}
    assert seed['lineage']['candidate_snapshot_sha256'] == digest(body)
    assert seed['lineage']['parent_manifest_sha256'] == digest(state['manifest'])
    assert canonical(seed) == canonical(load(parent))
    assert all(path.read_bytes() == old for path, old in before.items())
    ledger.close()


def test_rejected_draft_is_not_imported_and_aliases_use_prior_event_order(tmp_path):
    parent = fixture(tmp_path, rejected=True)
    assert len(load(parent)['requirements']) == 8
    ledger = parent[2]
    responses = [json.loads(x[0]) for x in ledger.db.execute("SELECT response FROM requests WHERE status='SETTLED'")]
    assert any(x['parameters'].get('requirements') and not x['parameters']['requirements'][0]['information'] for x in responses)
    assert any(any(ref.startswith('E') for ref in x['evidence_ids']) for x in responses)
    ledger.close()


@pytest.mark.parametrize('field,value', [('done', False), ('pending_effect', True), ('action', {})])
def test_nonterminal_or_pending_parent_refused(tmp_path, field, value):
    parent = fixture(tmp_path)
    change_state(parent[0], lambda s: s.update({field: value}))
    with pytest.raises(CandidateSeedError, match='parent_not_terminal'): load(parent)
    parent[2].close()


def test_active_parent_lock_refused_without_wait(tmp_path):
    parent = fixture(tmp_path)
    with (parent[0] / 'run.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(CandidateSeedError, match='parent_active'): load(parent)
    parent[2].close()


@pytest.mark.parametrize('kind', ['state', 'event', 'manifest', 'manifest_lineage'])
def test_nested_candidate_import_refused(tmp_path, kind):
    parent = fixture(tmp_path)
    if kind == 'state': change_state(parent[0], lambda s: s.update(candidate_import={}))
    elif kind == 'manifest': change_state(parent[0], lambda s: s['manifest'].update(candidate_seed={}))
    elif kind == 'manifest_lineage': change_state(parent[0], lambda s: s['manifest'].update(candidate_lineage={}))
    else:
        with sqlite3.connect(parent[0] / 'state.sqlite') as db:
            db.execute("UPDATE events SET kind='candidate_import' WHERE kind='report'")
    with pytest.raises(CandidateSeedError, match='nested_import'): load(parent)
    parent[2].close()


@pytest.mark.parametrize('field', ['requirements', 'analysis_items', 'analysis_resolution', 'drafted_clause_ids'])
def test_checkpoint_candidate_changes_are_not_authoritative(tmp_path, field):
    parent = fixture(tmp_path)
    def mutate(s):
        if field == 'requirements': s[field][0]['description'] += ' changed without version'
        elif field == 'analysis_items': s[field][0]['text'] += ' invented'
        elif field == 'analysis_resolution': s[field]['resolutions'][0]['targets'][0]['index'] = None
        else: s[field].pop()
    change_state(parent[0], mutate)
    with pytest.raises(CandidateSeedError): load(parent)
    parent[2].close()


def test_coherent_last_requirement_event_and_checkpoint_tampering_is_rejected(tmp_path):
    parent = fixture(tmp_path)
    from ada.domain.readiness import DataRequirement
    revised = copy.deepcopy(parent[3]['requirements'][0]); revised.pop('version')
    revised['description'] = 'Legal shape but never selected by settled model'
    revised = DataRequirement.parse(revised, {'S1', 'S2'}).record()
    change_state(parent[0], lambda s: s['requirements'].__setitem__(0, revised))
    with sqlite3.connect(parent[0] / 'state.sqlite') as db:
        row = db.execute("SELECT rowid FROM events WHERE kind='requirement' AND requirement_id='R-S1' ORDER BY rowid DESC").fetchone()
        db.execute('UPDATE events SET version=?,payload=? WHERE rowid=?', (revised['version'], json.dumps(revised), row[0]))
    with pytest.raises(CandidateSeedError, match='candidate_events_mismatch'): load(parent)
    parent[2].close()


def test_legal_but_undeclared_final_trace_is_not_imported(tmp_path):
    parent = fixture(tmp_path)
    trace = copy.deepcopy(parent[3]['analysis_resolution'])
    target = trace['resolutions'][0]['targets'][0]
    target.update(field='description', index=None, quote=parent[3]['requirements'][0]['description'])
    change_state(parent[0], lambda s: s.update(analysis_resolution=trace))
    change_event(parent[0], 'analysis_resolution', lambda p: (p.clear(), p.update(trace)), last=True)
    with pytest.raises(CandidateSeedError, match='candidate_events_mismatch'): load(parent)
    parent[2].close()


@pytest.mark.parametrize('attack', ['unknown', 'role', 'response', 'missing'])
def test_success_event_requires_original_settled_model_action(tmp_path, attack):
    parent = fixture(tmp_path)
    ledger = parent[2]; rid = parent[0].name + ':ada:1'
    if attack == 'unknown': ledger.db.execute("UPDATE requests SET status='UNKNOWN' WHERE id=?", (rid,))
    elif attack == 'role': ledger.db.execute("UPDATE requests SET role='planning_owner' WHERE id=?", (rid,))
    elif attack == 'missing': ledger.db.execute('DELETE FROM requests WHERE id=?', (rid,))
    else:
        raw = json.loads(ledger.db.execute('SELECT response FROM requests WHERE id=?', (rid,)).fetchone()[0])
        raw['reason'] = 'Different settled proposal'
        ledger.db.execute('UPDATE requests SET response=? WHERE id=?', (json.dumps(raw), rid))
    with pytest.raises(CandidateSeedError, match='request_not_settled|settled_action_mismatch'): load(parent)
    ledger.close()


def test_format_repair_is_explicitly_unsupported(tmp_path):
    parent = fixture(tmp_path)
    change_event(parent[0], 'model_usage', lambda p: p.update(format_repair={'repair_request_id': 'other'}))
    with pytest.raises(CandidateSeedError, match='format_repair_unsupported'): load(parent)
    parent[2].close()


def test_nonlegacy_parent_review_mode_is_explicitly_unsupported(tmp_path):
    parent = fixture(tmp_path)
    change_state(parent[0], lambda s: s['manifest'].update(condition_review_mode='counterexample_v1'))
    with pytest.raises(CandidateSeedError, match='condition_review_mode_unsupported'): load(parent)
    parent[2].close()


@pytest.mark.parametrize('kind,change', [
    ('gate', lambda p: p.update(allowed=False)),
    ('execution', lambda p: p.update(success=False)),
    ('evidence', lambda p: p.update(execution_id='another-run')),
])
def test_broken_success_chain_refused(tmp_path, kind, change):
    parent = fixture(tmp_path)
    change_event(parent[0], kind, change)
    with pytest.raises(CandidateSeedError): load(parent)
    parent[2].close()


def test_query_parameter_and_observation_links_cannot_be_spliced(tmp_path):
    parent = fixture(tmp_path)
    with sqlite3.connect(parent[0] / 'state.sqlite') as db:
        rows = db.execute("SELECT rowid,payload FROM events WHERE kind='evidence'").fetchall()
        row, p = next((row, json.loads(payload)) for row, payload in rows if json.loads(payload)['tool'] == 'inspect_source')
        p['parameters']['where'] = {'id': 'Different query'}
        db.execute('UPDATE events SET payload=? WHERE rowid=?', (json.dumps(p), row))
    with pytest.raises(CandidateSeedError, match='evidence_parameters'): load(parent)
    parent[2].close()


@pytest.mark.parametrize('attack', ['manifest', 'source', 'scope', 'run_id'])
def test_parent_versions_and_run_identity_bound(tmp_path, attack):
    parent = fixture(tmp_path)
    if attack == 'manifest': change_state(parent[0], lambda s: s['manifest'].update(specification_sha256='0' * 64))
    elif attack == 'source': change_state(parent[0], lambda s: s.update(source_version='another-source'))
    elif attack == 'scope':
        with pytest.raises(CandidateSeedError, match='validation_scope'):
            load_candidate_seed(*parent[:3], validation_scope={'deep_clause_ids': ['S8'], 'authority': 'fake'})
        parent[2].close(); return
    else:
        with sqlite3.connect(parent[0] / 'state.sqlite') as db:
            db.execute("UPDATE events SET run_id='another-run' WHERE kind='action'")
    with pytest.raises(CandidateSeedError): load(parent)
    parent[2].close()


def test_current_scope_and_original_shared_ledger_are_mandatory(tmp_path):
    parent = fixture(tmp_path)
    with pytest.raises(CandidateSeedError, match='validation_scope_required'):
        load_candidate_seed(*parent[:3])
    other = StageLedger(tmp_path / 'different-ledger', PLAN)
    with pytest.raises(CandidateSeedError, match='parent_not_registered'):
        load_candidate_seed(parent[0], parent[1], other, validation_scope=APPROVED_VALIDATION_SCOPE)
    other.close(); parent[2].close()


@pytest.mark.parametrize('attack', ['directory_symlink', 'database_symlink', 'wal', 'traversal'])
def test_unsafe_storage_refused(tmp_path, attack):
    parent = fixture(tmp_path)
    directory = parent[0]
    if attack == 'directory_symlink':
        link = tmp_path / directory.name; link.symlink_to(directory, target_is_directory=True)
        directory = link
    elif attack == 'database_symlink':
        db = directory / 'state.sqlite'; db.rename(directory / 'real.sqlite'); db.symlink_to(directory / 'real.sqlite')
    elif attack == 'wal':
        (directory / 'state.sqlite-wal').write_bytes(b'')
    else:
        directory = directory / '..' / directory.name
    with pytest.raises(CandidateSeedError):
        load_candidate_seed(directory, parent[1], parent[2], validation_scope=APPROVED_VALIDATION_SCOPE)
    parent[2].close()


def test_non_candidates_never_returned_even_if_parent_claims_approval(tmp_path):
    parent = fixture(tmp_path, queries=False, refine=False)
    change_state(parent[0], lambda s: s.update(approval={'approved': True}, acceptance={'passed': True},
        artifact={'view_path': 'never-read'}, requirements_refined=True, rejected_proposal={'untrusted': True}))
    seed = load(parent)
    assert len(seed['queries']) == 1  # Successful discovery remains a replay query.
    assert not {'approval', 'acceptance', 'artifact', 'requirements_refined', 'rejected_proposal'} & set(seed)
    assert seed['analysis_resolution']['semantic_acceptance'] is False
    parent[2].close()


@pytest.mark.parametrize('review', [False, True])
def test_complete_draft_can_have_no_investigation_queries(tmp_path, review):
    parent = fixture(tmp_path, review=review, stop_before_discovery=True)
    seed = load(parent)
    assert seed['queries'] == [] and len(seed['requirements']) == 8
    assert seed['analysis_resolution']['semantic_acceptance'] is False
    parent[2].close()


def test_empty_candidate_checkpoint_cannot_become_ready(tmp_path):
    parent = fixture(tmp_path)
    change_state(parent[0], lambda s: s.update(requirements=[]))
    with pytest.raises(CandidateSeedError, match='checkpoint_requirements'): load(parent)
    parent[2].close()


def test_changed_current_rules_and_posthoc_requirement_event_are_rejected(tmp_path):
    parent = fixture(tmp_path)
    parent[1].rules['invented'] = True
    with pytest.raises(CandidateSeedError, match='source_cache'): load(parent)
    parent[1].rules.pop('invented')
    with sqlite3.connect(parent[0] / 'state.sqlite') as db:
        db.execute("UPDATE events SET rowid=(SELECT MAX(rowid)+1 FROM events) WHERE rowid=(SELECT MIN(rowid) FROM events WHERE kind='requirement')")
    with pytest.raises(CandidateSeedError): load(parent)
    parent[2].close()
