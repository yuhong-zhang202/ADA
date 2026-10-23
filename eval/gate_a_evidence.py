"""Read-only Gate A data acceptance audit, not a new semantic review or stage approval.

The caller supplies the approved environment, not a review verdict. This module
has no model, spending, state-update, or arbitrary review-verdict interface.
New runs may supply their pre-sandbox host-registered semantic review; formal
results then come from rechecking actual data against that frozen coverage.
Hashes detect version changes; they do not prove meaning or protect a compromised host.
"""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.domain.readiness import DataRequirement
from ada.tools.validation.readiness import accept, accept_plan
from ada.state.readiness_review import verify_review_registration


class EvidenceAuditError(ValueError):
    pass


CONDITION_FIELDS = ('description', 'information', 'relationships', 'freshness',
                    'source_conditions', 'acceptance', 'alternative')
CODE_FILES = ('ada/tools/validation/readiness.py', 'ada/adapters/catalog.py',
              'ada/domain/readiness.py')
REVIEW_CODE_FILES = ('ada/domain/acceptance_plan.py', 'ada/state/readiness_review.py')


def _require(condition, reason):
    if not condition:
        raise EvidenceAuditError(reason)


def _same(left, right):
    """Compare JSON values without Python's bool/int/float equality coercion."""
    try:
        return canonical(left) == canonical(right)
    except (TypeError, ValueError):
        raise EvidenceAuditError('noncanonical_json') from None


def _root(path):
    path = Path(path)
    _require(not path.is_symlink() and path.is_dir(), 'unsafe_root')
    return path.resolve()


def _file(path, root, limit=65536):
    path = Path(path).absolute()
    _require('..' not in path.parts, 'unsafe_path')
    try:
        relative = path.relative_to(root)
    except ValueError:
        raise EvidenceAuditError('path_outside_root') from None
    current = root
    for part in relative.parts:
        current /= part
        _require(not current.is_symlink(), 'symlink_denied')
    _require(path.is_file() and path.stat().st_size <= limit, 'unsafe_or_missing_file')
    return path


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _code_hashes(manifest):
    import ada
    source_root = Path(ada.__file__).resolve().parent.parent
    hashes = {}
    files = CODE_FILES + REVIEW_CODE_FILES if manifest.get('independent_acceptance_required') else CODE_FILES
    for name in files:
        value = _sha((source_root / name).read_bytes())
        _require(manifest.get('code', {}).get('src/' + name) == value,
                 'validator_or_contract_code_changed')
        hashes['src/' + name] = value
    hashes['eval/gate_a_evidence.py'] = _sha(Path(__file__).read_bytes())
    return hashes


def _latest(events, kind):
    rows = [e for e in events if e['kind'] == kind]
    return rows[-1] if rows else None


def _alignment_before(events):
    plan = _latest(events, 'plan')
    rows = [event for event in events if event['kind'] == 'before_acceptance'
            and plan and event['sequence'] < plan['sequence']]
    return rows[-1] if rows else None


def _reviewed_plan(state, events, source):
    frozen = state.get('acceptance_plan')
    if frozen is None:
        return None
    _require(state['manifest'].get('independent_acceptance_required') is True,
             'acceptance_review_not_enabled')
    try:
        verify_review_registration(source, state, events)
    except (ValueError, KeyError, TypeError) as error:
        raise EvidenceAuditError('acceptance_review_invalid:' + str(error)) from None
    receipt = frozen['review']
    started = next(event for event in events if event['kind'] == 'independent_review_started'
                   and event['payload']['task_id'] == receipt['task_id'])
    frozen_event = _latest(events, 'acceptance_plan_frozen')
    before = _latest(events, 'before_acceptance')
    _require(_latest(events, 'approval')['sequence'] < started['sequence']
             and frozen_event['sequence'] < before['sequence'], 'acceptance_review_order')
    preparations = [event for event in events if event['kind'] == 'action'
                    and event['payload'].get('tool') == 'prepare_view']
    _require(all(before['sequence'] < event['sequence'] for event in preparations),
             'acceptance_review_after_sandbox')
    return frozen


def _historical(events, kind, expected):
    row = _latest(events, kind)
    _require(row is not None and _same(row['payload'], expected), kind + '_event_mismatch')
    return row['id']


def _execution_evidence(events, tool, observation, plan_id=None, after_sequence=None,
                        result_event=None):
    """Bind an observation to this run's allowed action and successful execution."""
    matches = [e for e in events if e['kind'] == 'evidence'
               and e['payload'].get('tool') == tool]
    _require(bool(matches), tool + '_evidence_missing')
    evidence = matches[-1]
    _require(_same(evidence['payload'].get('observation'), observation),
             tool + '_evidence_mismatch')
    by_id = {e['id']: e for e in events}
    execution = by_id.get(evidence['payload'].get('execution_id'), {})
    body = execution.get('payload', {})
    _require(execution.get('kind') == 'execution' and body.get('success') is True
             and body.get('tool') == tool, tool + '_execution_missing')
    gate = by_id.get(body.get('gate_id'), {})
    action = by_id.get(body.get('action_id'), {})
    _require(gate.get('kind') == 'gate' and gate['payload'].get('allowed') is True
             and gate['payload'].get('action_id') == action.get('id')
             and action.get('kind') == 'action' and action['payload'].get('tool') == tool,
             tool + '_action_link_mismatch')
    _require(action['sequence'] < gate['sequence'] < execution['sequence'] < evidence['sequence'],
             tool + '_event_order_mismatch')
    if after_sequence is not None:
        _require(after_sequence < action['sequence'], tool + '_prerequisite_order_mismatch')
    if result_event is not None:
        # The runtime records the actual acceptance result inside the gated
        # operation, before recording its successful execution and evidence.
        _require(gate['sequence'] < result_event['sequence'] < execution['sequence'],
                 tool + '_result_order_mismatch')
    if plan_id is not None:
        _require(_same(action['payload'].get('parameters'), {'plan_id': plan_id}),
                 'artifact_plan_mismatch')
    return evidence


def _alignment_evidence(state, events, source, plan, approval):
    """Match standalone alignment records to the actual successful operation."""
    matches = [e for e in events if e['kind'] == 'evidence'
               and e['payload'].get('tool') == 'align_plan']
    _require(bool(matches), 'align_plan_evidence_missing')
    evidence = matches[-1]
    observation = evidence['payload'].get('observation')
    recorded = [e for e in state.get('evidence', []) if e.get('id') == evidence['id']]
    _require(len(recorded) == 1 and recorded[0].get('tool') == 'align_plan'
             and _same(recorded[0].get('observation'), observation), 'align_plan_checkpoint_mismatch')
    actor = source.rules['actor']
    fields = {'actor', 'scope', 'document_ids', 'decision', 'explanation', 'usage',
              'natural_language_is_not_authority', 'plan_id', 'approved', 'before'}
    _require(isinstance(observation, dict) and set(observation) == fields,
             'align_plan_observation_contract')
    documents = observation['document_ids']
    original_before = _alignment_before(events)
    _require(original_before is not None, 'align_plan_before_missing')
    _require(observation['actor'] == actor['id']
             and observation['scope'] == 'approve_sandbox_identity_view'
             and observation['scope'] in actor['scope']
             and isinstance(documents, list) and bool(documents)
             and all(isinstance(ref, str) for ref in documents)
             and set(documents) <= {item['id'] for item in source.rules['facts']}
             and isinstance(observation['explanation'], str)
             and observation['natural_language_is_not_authority'] is True
             and observation['plan_id'] == plan['id']
             and _same(observation['before'], original_before['payload'])
             and evidence['payload'].get('source_version') == source.version,
             'align_plan_observation_mismatch')
    _require((approval is not None and observation['decision'] == 'approve'
              and observation['approved'] is True)
             or (approval is None and observation['decision'] in {'deny', 'unknown'}
                 and observation['approved'] is False), 'align_plan_approval_mismatch')
    before_event = original_before
    plan_event = _latest(events, 'plan')
    approval_event = _latest(events, 'approval')
    _require(approval_event is not None, 'align_plan_approval_event_missing')
    _execution_evidence(events, 'align_plan', observation, result_event=approval_event)
    by_id = {e['id']: e for e in events}
    execution = by_id[evidence['payload']['execution_id']]
    gate = by_id[execution['payload']['gate_id']]
    action = by_id[execution['payload']['action_id']]
    _require(gate['sequence'] < before_event['sequence'] < plan_event['sequence']
             < approval_event['sequence'] < execution['sequence'], 'align_plan_result_order_mismatch')
    parameters = action['payload'].get('parameters')
    _require(isinstance(parameters, dict) and set(parameters) == {
        'questions', 'bindings', 'mapping_source', 'data_sources', 'unresolved'}, 'align_plan_action_mismatch')
    data_sources = parameters['data_sources']
    _require(isinstance(data_sources, list) and all(isinstance(name, str) for name in data_sources)
             and _same(sorted(set(data_sources)), plan.get('data_sources'))
             and _same(parameters['bindings'], plan.get('bindings'))
             and parameters['mapping_source'] == plan.get('mapping_source')
             and _same(parameters['unresolved'], [])
             and plan.get('transformation') == 'identity_view_v1', 'align_plan_action_mismatch')
    return evidence


def _validate_state(state, events, source, approved):
    _require(state.get('done') is True, 'run_not_terminal')
    _require(not state.get('pending_effect') and not state.get('action'), 'run_effect_unresolved')
    _require(not state.get('acceptance_invalidated'), 'historical_acceptance_invalidated')
    source.check_unchanged()
    actual = {'source_version': source.version,
              **{name + '_sha256': digest(getattr(source, name))
                 for name in ('specification', 'rules', 'conditions')}}
    _require(set(approved) == set(actual) | {'validation_scope'}
             and all(_same(approved[k], v) for k, v in actual.items()), 'environment_not_approved')
    manifest = state.get('manifest', {})
    _require(state.get('source_version') == source.version
             and _same(manifest.get('source_manifest'), source.manifest)
             and manifest.get('specification_sha256') == actual['specification_sha256']
             and manifest.get('conditions_sha256') == actual['conditions_sha256']
             and _same(manifest.get('validation_scope'), approved['validation_scope']),
             'run_environment_mismatch')
    _historical(events, 'manifest', manifest)
    _historical(events, 'use_case', source.specification)
    initial = {kind: [e for e in events if e['kind'] == kind] for kind in ('use_case', 'manifest')}
    _require(all(len(rows) == 1 for rows in initial.values()), 'initialization_event_count_mismatch')
    manifest_sequence = initial['manifest'][0]['sequence']
    _require(initial['use_case'][0]['sequence'] < manifest_sequence
             and all(manifest_sequence < e['sequence'] for e in events
                     if e['kind'] not in initial), 'initialization_event_order_mismatch')
    hashes = _code_hashes(manifest)
    refs = {c['id'] for c in source.specification['clauses']}
    requirements = state.get('requirements')
    _require(isinstance(requirements, list), 'requirements_missing')
    versions = {}
    for item in requirements:
        _require(isinstance(item, dict), 'requirement_invalid')
        body = {k: v for k, v in item.items() if k != 'version'}
        try:
            parsed = DataRequirement.parse(body, refs)
        except (ValueError, TypeError, KeyError):
            raise EvidenceAuditError('requirement_invalid') from None
        _require(parsed.id not in versions and parsed.version == item.get('version'),
                 'requirement_version_mismatch')
        versions[parsed.id] = parsed.version
    recorded = {}
    requirement_events = {}
    for event in events:
        if event['kind'] == 'requirement':
            recorded[event['payload'].get('id')] = event['payload']
            requirement_events[event['payload'].get('id')] = event
    _require(_same(recorded, {r['id']: r for r in requirements}), 'requirement_event_mismatch')
    scope = set(approved['validation_scope']['deep_clause_ids'])
    _require(all(set(r['specification_refs']) <= scope for r in requirements
                 if r['coverage'] == 'deep'), 'requirement_scope_changed')
    plan, approval = state.get('plan'), state.get('approval')
    for kind, value in (('plan', plan), ('approval', approval),
                        ('before_acceptance', state.get('before')),
                        ('acceptance', state.get('acceptance'))):
        event = _latest(events, kind)
        if event is not None:
            _require(_same(event['payload'], value), kind + '_event_mismatch')
        elif value is not None:
            raise EvidenceAuditError(kind + '_event_missing')
    if plan:
        _historical(events, 'plan', plan)
        _require(plan.get('id') == digest({k: v for k, v in plan.items() if k != 'id'})
                 and _same(plan.get('requirement_versions'), versions)
                 and plan.get('source_version') == source.version
                 and plan.get('rules_version') == actual['rules_sha256']
                 and plan.get('conditions_version') == actual['conditions_sha256'],
                 'plan_version_mismatch')
        plan_event = _latest(events, 'plan')
        before_event = _alignment_before(events)
        _require(before_event is not None
                 and manifest_sequence < before_event['sequence'] < plan_event['sequence']
                 and all(e['sequence'] < before_event['sequence'] for e in requirement_events.values()),
                 'plan_requirement_order_mismatch')
        by_id = {e['id']: e for e in events}
        basis = plan.get('evidence_ids')
        _require(isinstance(basis, list) and basis and all(isinstance(ref, str) for ref in basis)
                 and len(set(basis)) == len(basis)
                 and all(ref in by_id and by_id[ref]['kind'] == 'evidence'
                         and by_id[ref]['payload'].get('source_version') == source.version
                         and manifest_sequence < by_id[ref]['sequence'] < plan_event['sequence']
                         for ref in basis), 'plan_basis_order_mismatch')
        deep = {r['id'] for r in requirements if r['coverage'] == 'deep'}
        bindings = plan.get('bindings', {})
        checks = {c['id'] for c in source.conditions['checks']}
        _require(set(bindings) == deep and all(isinstance(v, list) and v
                 and all(isinstance(x, str) for x in v) and set(v) <= checks
                 for v in bindings.values()), 'plan_bindings_invalid')
        _require({x for values in bindings.values() for x in values} == checks,
                 'plan_check_coverage_missing')
    if approval:
        _historical(events, 'approval', approval)
        actor = source.rules['actor']
        _require(bool(plan) and approval.get('plan_id') == plan['id']
                 and _same(approval.get('requirement_versions'), versions)
                 and approval.get('source_version') == source.version
                 and approval.get('rules_version') == actual['rules_sha256']
                 and approval.get('actor') == actor['id']
                 and approval.get('actor_version') == actor['version']
                 and approval.get('scope') == 'approve_sandbox_identity_view'
                 and approval['scope'] in actor['scope'], 'approval_version_mismatch')
        _require(_latest(events, 'plan')['sequence'] < _latest(events, 'approval')['sequence'],
                 'approval_plan_order_mismatch')
    if plan:
        _alignment_evidence(state, events, source, plan, approval)
    _reviewed_plan(state, events, source)
    return actual, hashes


def _audit_snapshot(state, events, source, sandbox_root, approved, run_id):
    actual, hashes = _validate_state(state, events, source, approved)
    frozen = state.get('acceptance_plan')
    missing = []
    requirements = state['requirements']
    if not requirements:
        missing.append('requirements_empty')
    covered_refs = {ref for r in requirements for ref in r['specification_refs']}
    if covered_refs != {c['id'] for c in source.specification['clauses']}:
        missing.append('specification_clause_coverage_incomplete')
    if {ref for r in requirements if r['coverage'] == 'deep' for ref in r['specification_refs']} != set(approved['validation_scope']['deep_clause_ids']):
        missing.append('deep_scope_coverage_incomplete')
    artifact = state.get('artifact')
    artifact_bytes = None
    links = {'manifest_event': _latest(events, 'manifest')['id']}
    if artifact:
        _require(bool(state.get('plan')) and bool(state.get('approval')), 'artifact_without_approval')
        _require(artifact.get('source_version') == source.version, 'artifact_source_mismatch')
        attempt = artifact.get('attempt_id')
        _require(isinstance(attempt, str) and re.fullmatch(r'[a-f0-9]{32}', attempt), 'unsafe_attempt_id')
        path = _file(artifact.get('view_path', ''), sandbox_root)
        _require(path == sandbox_root / attempt / 'output' / 'view.tsv', 'artifact_attempt_path_mismatch')
        artifact_event = _execution_evidence(events, 'prepare_view', artifact, state['plan']['id'],
                                            after_sequence=_latest(events, 'approval')['sequence'])
        _require(artifact_event['payload'].get('source_version') == source.version,
                 'artifact_event_source_mismatch')
        links['artifact_evidence'] = artifact_event['id']
        artifact_bytes = path.read_bytes()
    else:
        missing.append('artifact_absent')
        _require(not state.get('acceptance'), 'acceptance_without_artifact')
        _require(not any(e['kind'] == 'evidence' and e['payload'].get('tool') == 'prepare_view'
                         for e in events), 'artifact_evidence_mismatch')
    # The validator reads sealed copies, not an artifact changing between its
    # initial parse and final digest. Original inputs are checked again afterward.
    with tempfile.TemporaryDirectory(prefix='ada-evidence-audit-') as temporary:
        snapshot_root = Path(temporary) / 'source'
        snapshot_root.mkdir()
        for name, expected in source.manifest['files'].items():
            payload = _file(source.root / name, source.root).read_bytes()
            _require(_sha(payload) == expected, 'source_changed_during_audit')
            target = snapshot_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        (snapshot_root / 'manifest.json').write_bytes(canonical(source.manifest))
        snapshot = CatalogSource(snapshot_root)
        kwargs = {'acceptance_plan': frozen, 'requirements': requirements,
                  'execution_plan': state['plan']} if frozen else {}
        before = accept_plan(snapshot, None, **kwargs) if frozen else accept(snapshot)
        after = None
        if artifact_bytes is not None:
            view = Path(temporary) / 'view.tsv'
            view.write_bytes(artifact_bytes)
            after = accept_plan(snapshot, view, **kwargs) if frozen else accept(snapshot, view)
    history_before, history_after = state.get('before'), state.get('acceptance')
    if history_before is not None:
        links['before_event'] = _historical(events, 'before_acceptance', history_before)
        _require(_same(before, history_before), 'historical_before_mismatch')
        if frozen:
            _require(_same(accept(source), _alignment_before(events)['payload']),
                     'historical_alignment_before_mismatch')
    else:
        missing.append('historical_before_absent')
    if history_after is not None:
        links['acceptance_event'] = _historical(events, 'acceptance', history_after)
        acceptance_event = _execution_evidence(events, 'accept_requirements', history_after,
                                              after_sequence=artifact_event['sequence'],
                                              result_event=_latest(events, 'acceptance'))
        _require(acceptance_event['payload'].get('source_version') == source.version
                 and artifact_event['sequence'] < acceptance_event['sequence'], 'acceptance_artifact_link_mismatch')
        links['acceptance_evidence'] = acceptance_event['id']
        _require(_same(after, history_after), 'historical_after_mismatch')
    else:
        missing.append('historical_after_absent')
    source.check_unchanged()
    if artifact_bytes is not None:
        _require(_file(path, sandbox_root).read_bytes() == artifact_bytes, 'artifact_changed_during_audit')
    conditions = []
    bindings = (state.get('plan') or {}).get('bindings', {})
    for requirement in requirements:
        if requirement['coverage'] != 'deep':
            continue
        for field in CONDITION_FIELDS:
            value = requirement[field]
            entries = list(enumerate(value)) if isinstance(value, list) else [(None, value)]
            for index, text in entries:
                conditions.append({'requirement_id': requirement['id'], 'requirement_version': requirement['version'],
                    'field': field, 'index': index, 'exact_text': text, 'text_sha256': digest(text),
                    'semantic_coverage': 'UNVERIFIED', 'formal_outcome': None,
                    'candidate_bindings': bindings.get(requirement['id'], []),
                    'binding_scope': 'model-selected requirement-level checks; condition coverage is not established'})
    if frozen:
        results = {item['condition_id']: item for item in (after or {}).get('condition_results', [])}
        conditions = []
        before_results = {item['condition_id']: item for item in before['condition_results']}
        for item in frozen['candidate']['conditions']:
            checked = results.get(item['condition_id'], {})
            outcome = checked.get('formal_outcome')
            if outcome == 'PASS' and before_results[item['condition_id']]['passed'] is not True:
                outcome = 'FIXED'
            conditions.append(dict(item, semantic_coverage=checked.get('semantic_coverage', 'UNVERIFIED'),
                                   formal_outcome=outcome))
        if any(not item['check_ids'] for item in conditions):
            missing.append('unsupported_requirement_conditions')
    else:
        missing.append('independent_semantic_coverage_review_required')
    formal = 'INCOMPLETE'
    if frozen and not missing and after and after['formal_outcome'] == 'PASS':
        formal = 'FIXED' if any(item['formal_outcome'] == 'FIXED' for item in conditions) else 'PASS'
    return {'audit_version': 'gate-a-evidence-audit-v2' if frozen else 'gate-a-evidence-audit-v1', 'run_id': run_id,
        'run_manifest_sha256': digest(state['manifest']), 'code_commit': state['manifest'].get('commit'),
        **actual, 'validator_hashes': hashes, 'source_files_sha256': source.manifest['files'],
        'specification': source.specification, 'rules': source.rules,
        'source_manifest': source.manifest, 'validation_scope': approved['validation_scope'],
        'requirements_sha256': digest(requirements), 'requirements': requirements,
        'candidate_continuation': {'lineage': state['manifest'].get('candidate_lineage'),
            'parent_provenance': 'NOT_INDEPENDENTLY_AUDITED' if state['manifest'].get('candidate_lineage') else 'NOT_APPLICABLE',
            'source_revalidation_events': [dict(event_id=e['id'], **e['payload']) for e in events
                                           if e['kind']=='source_revalidation'],
            'scope': 'Child artifact and acceptance are audited below; listed parent links alone are not proof of parent provenance.'},
        'conditions': conditions, 'check_definitions': source.conditions['checks'],
        'artifact': artifact, 'artifact_sha256': _sha(artifact_bytes) if artifact_bytes is not None else None,
        'event_links': links, 'missing': missing,
        'historical_comparison': {'before': 'MATCH' if history_before is not None else 'UNVERIFIED',
                                  'after': 'MATCH' if history_after is not None else 'UNVERIFIED'},
        'actual_recheck': {'before': before, 'after': after},
        'acceptance_plan': frozen,
        'formal_outcome': formal, 'semantic_coverage': (after or {}).get('semantic_coverage', 'UNVERIFIED'),
        'deep_scope_ready': formal in {'PASS', 'FIXED'}, 'whole_target_ready': False,
        'limits': ['No model calls, budget changes or original-state writes.',
                   'Independent review supports coverage; candidate bindings and matching hashes alone do not establish it.',
                   'Events are host records, not cryptographically authenticated provenance.',
                   'This audit does not attest provider execution, autonomy, budget accounting or overall Gate A acceptance.',
                   'Fresh checks are an audit; absent historical acceptance is never backfilled.']}


def audit_run(run_directory, source, sandbox_root, *, approved_environment):
    """Audit one terminal run; an explicit fixture authority is allowed in tests."""
    directory, sandbox_root = _root(run_directory), _root(sandbox_root)
    run_id = directory.name
    _require(re.fullmatch(r'[a-f0-9]{32}', run_id), 'unsafe_run_id')
    database = _file(directory / 'state.sqlite', directory, 64 * 1024 * 1024)
    lock = _file(directory / 'run.lock', directory)
    with lock.open('rb') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise EvidenceAuditError('run_active') from None
        try:
            # The current store uses rollback journals. Refuse WAL rather than
            # creating shared-memory sidecars or reading an incomplete immutable
            # view of a terminal database whose latest records remain in WAL.
            with database.open('rb') as stream:
                header = stream.read(20)
            _require(header[:16] == b'SQLite format 3\x00' and header[18:20] == b'\x01\x01',
                     'unsupported_sqlite_journal_mode')
            connection = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
            try:
                connection.execute('PRAGMA query_only=ON')
                connection.execute('BEGIN')
                ids = {r[0] for r in connection.execute('SELECT DISTINCT run_id FROM events')}
                _require(ids == {run_id}, 'event_run_mismatch')
                row = connection.execute('SELECT body FROM checkpoint WHERE singleton=1').fetchone()
                _require(row is not None, 'checkpoint_missing')
                state = json.loads(row[0])
                events = [{'sequence': r[0], 'id': r[1], 'kind': r[2], 'payload': json.loads(r[3])}
                          for r in connection.execute('SELECT rowid,id,kind,payload FROM events ORDER BY rowid')]
                return _audit_snapshot(state, events, source, sandbox_root, approved_environment, run_id)
            finally:
                connection.close()
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-directory', type=Path, required=True)
    parser.add_argument('--environment', type=Path, required=True)
    parser.add_argument('--sandbox-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New JSON file; existing paths are never overwritten.')
    args = parser.parse_args(argv)
    from ada.cli_gate_a import check_approved_environment, APPROVED_COMPONENTS, APPROVED_ENVIRONMENT, APPROVED_VALIDATION_SCOPE
    source = CatalogSource(args.environment)
    check_approved_environment(source)
    approved = {'source_version': APPROVED_ENVIRONMENT, 'validation_scope': APPROVED_VALIDATION_SCOPE,
                **{k + '_sha256': v for k, v in APPROVED_COMPONENTS.items()}}
    result = audit_run(args.run_directory, source, args.sandbox_root, approved_environment=approved)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
