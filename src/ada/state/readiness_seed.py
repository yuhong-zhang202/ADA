"""Read-only provenance checks for reusable *candidates*, never acceptance.

Only the clause-drafting route is supported. Its accepted model definitions and
trace are replayed from settled responses; approvals, effects, outcomes and
unknown/rejected replies are not exported. Hashes detect inconsistencies, not
host tampering: the existing event database has no cryptographic signatures.
"""
import copy
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3

from ada.adapters.catalog import canonical, digest
from ada.domain.contracts import Action
from ada.domain.readiness import (DataRequirement, MAX_REQUIREMENTS, merge_revision,
    validate_analysis, validate_revision, validate_revision_access, validate_scope)
from ada.domain.requirement_drafting import append_clause_batch
from ada.domain.requirement_review import merge_clause_review, validate_condition_reviews
from ada.domain.requirement_trace import analysis_items, resolve_analysis, resolve_pointer_analysis
from ada.policies.readiness import check


SEED_VERSION = 'candidate-seed-v1'
QUERIES = {'discover_sources', 'inspect_source', 'profile_source', 'test_relationship'}
DEFINITIONS = {'draft_requirements', 'review_requirements', 'refine_requirements'}
PROVEN_TOOLS = QUERIES | DEFINITIONS | {'analyze_requirements', 'read_requirement', 'retrieve_evidence'}
SIDE_KINDS = {'analysis_resolution', 'requirements_revised', 'condition_review', 'requirement'}


class CandidateSeedError(ValueError):
    pass


def _require(condition, reason):
    if not condition:
        raise CandidateSeedError('candidate_seed_' + reason)


def _same(left, right, reason):
    _require(canonical(left) == canonical(right), reason)


def _safe_directory(value):
    path = Path(value).absolute()
    _require('..' not in path.parts, 'unsafe_parent_path')
    _require(all(not p.is_symlink() for p in (path, *path.parents)), 'parent_symlink')
    _require(path.is_dir() and re.fullmatch('[a-f0-9]{32}', path.name), 'parent_directory')
    return path


def _read_parent(directory):
    """Caller holds the original run lock; never create/open a writable store."""
    path = directory / 'state.sqlite'
    _require(not path.is_symlink() and path.is_file(), 'unsafe_database')
    _require(path.resolve().parent == directory and path.stat().st_size <= 64 * 1024 * 1024,
             'unsafe_database')
    _require(not any((directory / ('state.sqlite' + suffix)).exists()
                     or (directory / ('state.sqlite' + suffix)).is_symlink()
                     for suffix in ('-wal', '-shm', '-journal')), 'database_sidecar')
    with path.open('rb') as handle:
        header = handle.read(100)
    _require(header[:16] == b'SQLite format 3\x00' and header[18:20] == b'\x01\x01', 'database_mode')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        rows = db.execute('SELECT singleton,body FROM checkpoint').fetchall()
        _require(len(rows) == 1 and rows[0][0] == 1, 'checkpoint')
        state = json.loads(rows[0][1])
        cursor = db.execute('SELECT rowid,id,run_id,requirement_id,version,kind,time,payload FROM events ORDER BY rowid')
        events = [dict(zip(('sequence','id','run_id','requirement_id','version','kind','time','payload'), row))
                  for row in cursor.fetchmany(10001)]
        _require(0 < len(events) <= 10000, 'event_count')
        for event in events:
            event['payload'] = json.loads(event['payload'])
    return state, events


def _validate_parent(state, events, directory, source, ledger, validation_scope):
    _require(state.get('done') is True and not state.get('pending_effect') and 'action' not in state,
             'parent_not_terminal')
    _require(all(e['run_id'] == directory.name for e in events), 'event_run_id')
    _require(not any(e['kind'] == 'candidate_import' for e in events)
             and not any(k in state for k in ('candidate_import', 'candidate_seed', 'lineage')), 'nested_import')
    manifest = state['manifest']
    # v1 imports replay only source queries, not a live knowledge ACL/session.
    # Do not strip provenance from requirements derived from revocable material.
    # Supporting that continuation needs a new, separately validated seed format.
    _require('knowledge' not in manifest, 'knowledge_lineage_unsupported')
    _require(not any(k in manifest for k in ('candidate_import', 'candidate_seed', 'candidate_lineage', 'lineage')), 'nested_import')
    for flag in ('clause_drafting', 'requirement_analysis', 'requirement_traceability'):
        _require(manifest.get(flag) is True, 'unsupported_route')
    _require(manifest.get('analysis_reference_mode', 'quote') in {'quote', 'field_pointer_v1', 'field_pointer_v2'},
             'reference_mode')
    _require(manifest.get('condition_review_mode', 'legacy') == 'legacy', 'condition_review_mode_unsupported')
    registered = ledger.db.execute('SELECT manifest FROM runs WHERE id=?', (directory.name,)).fetchone()
    _require(registered is not None, 'parent_not_registered')
    _same(manifest, json.loads(registered[0]), 'registered_manifest_mismatch')
    # The current caller supplies public, approved scope independently of the
    # parent. No CLI import and no authorization inferred from historic data.
    _require(isinstance(validation_scope, dict) and bool(validation_scope), 'validation_scope_required')
    _same(manifest.get('validation_scope'), validation_scope, 'validation_scope')
    source.check_unchanged()
    _same(state.get('source_version'), source.version, 'source_version')
    _same(manifest.get('source_manifest'), source.manifest, 'source_manifest')
    for name in ('specification', 'conditions', 'rules'):
        _same(getattr(source, name), json.loads((source.root / (name + '.json')).read_bytes()), 'source_cache')
        if name != 'rules' or 'rules_sha256' in manifest:
            _same(manifest.get(name + '_sha256'), digest(getattr(source, name)), name + '_version')
    # source_manifest equality plus check_unchanged pins rules.json even when
    # the older manifest has no separate rules_sha256 field.
    _require(events[0]['kind'] == 'use_case' and len(events) > 1 and events[1]['kind'] == 'manifest', 'initial_events')
    _same(events[0]['payload'], source.specification, 'use_case')
    _same(events[1]['payload'], manifest, 'manifest_event')
    _require(sum(e['kind'] == 'manifest' for e in events) == 1
             and sum(e['kind'] == 'use_case' for e in events) == 1, 'initial_events')
    _require(any(e['kind'] == 'report' for e in events), 'terminal_report_missing')
    clauses = [c['id'] for c in source.specification['clauses']]
    _same(state.get('drafted_clause_ids'), clauses, 'incomplete_clause_drafting')
    return manifest


def _settled_action(block, evidence, run_id, ledger):
    payload = block['event']['payload']
    _require(payload.get('origin') == 'model', 'candidate_not_model_selected')
    _require(type(payload.get('call')) is int and payload['call'] > 0, 'model_call')
    request_id = f"{run_id}:ada:{payload['call'] - 1}"
    row = ledger.db.execute('SELECT run_id,role,status,response,error FROM requests WHERE id=?', (request_id,)).fetchone()
    _require(row is not None and row[0] == run_id and row[1] == 'ada' and row[2] == 'SETTLED'
             and isinstance(row[3], str) and row[4] is None, 'request_not_settled')
    _require(block['usage'] is not None and not block['usage']['payload'].get('format_repair'),
             'format_repair_unsupported')
    raw = Action.parse(json.loads(row[3]))
    aliases = {f'E{i+1}': e['id'] for i, e in enumerate(evidence)}
    raw.evidence_ids = [aliases.get(ref, ref) for ref in raw.evidence_ids]
    if raw.tool == 'retrieve_evidence' and isinstance(raw.parameters.get('evidence_id'), str):
        ref = raw.parameters['evidence_id']
        raw.parameters['evidence_id'] = aliases.get(ref, ref)
    for note in raw.parameters.get('condition_reviews', []) if isinstance(raw.parameters.get('condition_reviews'), list) else []:
        if isinstance(note, dict) and isinstance(note.get('evidence_ids'), list):
            note['evidence_ids'] = [aliases.get(ref, ref) if isinstance(ref, str) else ref for ref in note['evidence_ids']]
    _same(vars(raw), vars(block['action']), 'settled_action_mismatch')
    return request_id


def _definitions(action, state, source):
    p, tool = action.parameters, action.tool
    previous = state['requirements']
    _require(isinstance(p['requirements'], list) and 1 <= len(p['requirements']) <= MAX_REQUIREMENTS, 'requirement_count')
    refs = {c['id'] for c in source.specification['clauses']}
    updates = [DataRequirement.parse(r, refs).record() for r in p['requirements']]
    requirements = updates
    drafted, reviewed = state['drafted_clause_ids'], state['reviewed_clause_ids']
    batching = tool == 'draft_requirements'
    reviewing = tool == 'review_requirements' and state['manifest'].get('clause_requirement_review')
    complete = True
    if reviewing:
        requirements, reviewed = merge_clause_review(source.specification, reviewed, previous, updates)
    notes = None
    if state['manifest'].get('clause_requirement_review') and tool in {'review_requirements', 'refine_requirements'}:
        notes = validate_condition_reviews(p['condition_reviews'], previous, updates, state['evidence'],
                                           action.evidence_ids, investigated=tool == 'refine_requirements')
    if batching:
        requirements, drafted, complete = append_clause_batch(source.specification, state['manifest']['validation_scope'],
                                                               drafted, previous, updates)
    if not batching or complete:
        validate_scope(requirements, state['manifest']['validation_scope'])
    if tool == 'refine_requirements':
        validate_revision_access(previous, updates, state['evidence'], action.evidence_ids)
        requirements = merge_revision(previous, updates)
    if tool == 'review_requirements':
        validate_revision(previous, requirements)
    ids = {r['id'] for r in requirements}
    _require(len(ids) == len(requirements) and all(set(r['dependencies']) <= ids and r['id'] not in r['dependencies']
                                                for r in requirements), 'requirement_dependencies')
    if not batching or complete:
        _require({ref for r in requirements for ref in r['specification_refs']} == refs, 'clause_coverage')
    items = state['analysis_items']
    if batching or reviewing:
        clause = drafted[-1] if batching else reviewed[-1]
        allowed = {i['id'] for i in items if i['clause_id'] == clause}
        _require(all(x.get('analysis_id') in allowed for x in p['resolutions'] + p['exclusions']), 'trace_outside_clause')
        if batching:
            items = [i for i in items if i['clause_id'] in drafted]
    mode = state['manifest'].get('analysis_reference_mode', 'quote')
    resolver = resolve_pointer_analysis if mode in {'field_pointer_v1', 'field_pointer_v2'} else resolve_analysis
    trace = resolver(items, requirements, source.specification, p['resolutions'], p['exclusions'],
                     state.get('analysis_resolution') if batching or reviewing or tool == 'refine_requirements' else None,
                     **({'reference_mode': mode} if resolver is resolve_pointer_analysis else {}))
    side = [('analysis_resolution', trace)]
    if tool in {'review_requirements', 'refine_requirements'}:
        side.append(('requirements_revised', {'previous_versions': {r['id']: r['version'] for r in previous},
                                             'new_versions': {r['id']: r['version'] for r in requirements}}))
    if notes is not None:
        side.append(('condition_review', notes))
    side.extend(('requirement', r) for r in requirements)
    state.update(requirements=requirements, analysis_resolution=trace, drafted_clause_ids=drafted, reviewed_clause_ids=reviewed)
    if batching:
        state['phase'] = ('requirement_review' if state['manifest'].get('clause_requirement_review') else 'discovery') if complete else 'requirements'
    elif reviewing:
        state['phase'] = 'discovery' if len(reviewed) == len(source.specification['clauses']) else 'requirement_review'
    else:
        state['phase'] = 'discovery' if tool == 'review_requirements' else 'investigation'
        if tool == 'refine_requirements':
            state['requirements_refined'] = True
    observation = {'requirements_version': digest(requirements), 'count': len(requirements),
        'coverage': 'clause references checked; semantic coverage needs independent evaluation',
        'drafted_clause_ids': drafted if batching else None, 'draft_complete': complete}
    return side, observation


def _replay(events, manifest, source, run_id, ledger):
    state = {'manifest': manifest, 'phase': 'requirement_analysis', 'requirements': [], 'analysis_items': [],
             'evidence': [], 'drafted_clause_ids': [], 'reviewed_clause_ids': [], 'discovered': False, 'tool_calls': 0}
    queries, block, usage = [], None, None
    last_call = 0
    for event in events[2:]:
        kind, p = event['kind'], event['payload']
        if kind == 'model_usage':
            usage = event
        elif kind == 'action':
            _require(block is None or (block['gate'] is not None and (block['gate']['payload']['allowed'] is False
                     or block['execution'] is not None and block['execution']['payload']['success'] is False)), 'unfinished_action_chain')
            action = Action.parse({k: p[k] for k in ('tool', 'parameters', 'reason', 'evidence_ids')})
            if p.get('origin') == 'model':
                _require(type(p.get('call')) is int and p['call'] > last_call, 'model_call_order')
                last_call = p['call']
            block = {'event': event, 'action': action, 'usage': usage, 'gate': None, 'execution': None, 'side': []}
            usage = None
        elif kind == 'gate':
            _require(block is not None and block['gate'] is None and block['execution'] is None
                     and p['action_id'] == block['event']['id'] and type(p['allowed']) is bool, 'gate_chain')
            block['gate'] = event
        elif kind in SIDE_KINDS:
            _require(block is not None and block['gate'] is not None and block['gate']['payload']['allowed'] is True
                     and block['execution'] is None, 'candidate_event_order')
            block['side'].append(event)
        elif kind == 'execution':
            _require(block is not None and block['execution'] is None and block['gate'] is not None
                     and block['gate']['payload']['allowed'] is True and p['action_id'] == block['event']['id']
                     and p['gate_id'] == block['gate']['id'] and p['tool'] == block['action'].tool
                     and type(p['success']) is bool, 'execution_chain')
            block['execution'] = event
            block['prior_tool_calls'] = state['tool_calls']
            state['tool_calls'] += 1
        elif kind == 'evidence':
            _require(block is not None and block['execution'] is not None
                     and block['execution']['payload']['success'] is True
                     and p['execution_id'] == block['execution']['id']
                     and event['sequence'] == block['execution']['sequence'] + 1, 'evidence_chain')
            action = block['action']
            _same(p.get('source_version'), source.version, 'evidence_source')
            _same(p['tool'], action.tool, 'evidence_tool')
            if action.tool in {'inspect_source', 'profile_source', 'test_relationship', 'read_requirement'}:
                _same(p.get('parameters'), action.parameters, 'evidence_parameters')
            if action.tool in PROVEN_TOOLS:
                request_id = _settled_action(block, state['evidence'], run_id, ledger)
                allowed, _ = check(action, dict(state, tool_calls=block['prior_tool_calls']))
                _require(allowed, 'candidate_gate_recheck')
                expected_side, expected_observation = [], None
                if action.tool == 'analyze_requirements':
                    validate_analysis(action.parameters['analyses'], {c['id'] for c in source.specification['clauses']})
                    state['analysis_items'] = analysis_items(action.parameters['analyses'])
                    state['phase'] = 'requirements'
                    expected_observation = {'analyses': action.parameters['analyses'], 'model_candidate_analysis': True, 'formal_acceptance': False}
                elif action.tool in DEFINITIONS:
                    expected_side, expected_observation = _definitions(action, state, source)
                elif action.tool == 'read_requirement':
                    found = [r for r in state['requirements'] if r['id'] == action.parameters['requirement_id']]
                    _require(len(found) == 1, 'read_requirement')
                    expected_observation = {'requirement': found[0], 'read_only': True}
                elif action.tool == 'retrieve_evidence':
                    found = [e for e in state['evidence'] if e['id'] == action.parameters['evidence_id']]
                    _require(len(found) == 1, 'retrieve_evidence')
                    expected_observation = found[0]['observation']
                else:
                    _same(p['observation'].get('source_version'), source.version, 'query_source')
                    queries.append({'tool': action.tool, 'parameters': copy.deepcopy(action.parameters),
                        'observation_sha256': digest(p['observation']), 'parent_action_id': block['event']['id'],
                        'parent_evidence_id': event['id'], 'parent_request_id': request_id})
                    if action.tool == 'discover_sources':
                        state.update(discovered=True, phase='investigation')
                _same([(e['kind'], e['payload']) for e in block['side']], expected_side, 'candidate_events_mismatch')
                for side in block['side']:
                    if side['kind'] == 'requirement':
                        _same([side['requirement_id'], side['version']],
                              [side['payload']['id'], side['payload']['version']], 'requirement_event_identity')
                if expected_observation is not None:
                    _same(p['observation'], expected_observation, 'candidate_observation')
            else:
                _require(not block['side'], 'unproven_candidate_events')
                if action.tool == 'align_plan':
                    state['plan'] = {'parent_only': True}
            entry = {k: p[k] for k in ('tool', 'observation', 'parameters') if k in p}
            state['evidence'].append(dict(entry, id=event['id']))
            block = None
    _require(block is None or (block['gate'] is not None and (block['gate']['payload']['allowed'] is False
             or block['execution'] is not None and block['execution']['payload']['success'] is False)), 'unfinished_action_chain')
    return state, queries


def load_candidate_seed(parent_directory, source, ledger, *, validation_scope=None):
    """Load complete, provenance-checked candidates without effects or acceptance.

    The caller must re-review every clause and replay returned queries through
    current gates, comparing their observations, before new alignment/approval.
    This function neither writes databases nor performs those source queries.
    Unsupported historic format-repaired actions fail closed. validation_scope
    must be explicitly supplied by the currently authorized caller; omission is
    rejected instead of treating the parent's scope as fresh authorization.
    """
    directory = _safe_directory(parent_directory)
    lock_path = directory / 'run.lock'
    _require(not lock_path.is_symlink() and lock_path.is_file(), 'unsafe_lock')
    fd = os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise CandidateSeedError('candidate_seed_parent_active') from None
        try:
            state, events = _read_parent(directory)
            manifest = _validate_parent(state, events, directory, source, ledger, validation_scope)
            replayed, queries = _replay(events, manifest, source, directory.name, ledger)
            for field in ('requirements', 'analysis_items', 'analysis_resolution', 'drafted_clause_ids', 'evidence'):
                _same(state.get(field), replayed.get(field), 'checkpoint_' + field)
            _same(state.get('reviewed_clause_ids', []), replayed['reviewed_clause_ids'], 'checkpoint_reviewed_clauses')
            _require(bool(replayed['requirements']) and bool(replayed['analysis_items']), 'empty_candidates')
            validate_scope(replayed['requirements'], manifest['validation_scope'])
            payload = {key: replayed[key] for key in ('requirements', 'analysis_items', 'analysis_resolution')}
            payload['queries'] = queries
            return {'lineage': {'seed_version': SEED_VERSION, 'parent_run_id': directory.name,
                'parent_manifest_sha256': digest(manifest), 'candidate_snapshot_sha256': digest(payload),
                'source_version': source.version, 'parent_event_sha256': digest(events)}, **payload}
        except CandidateSeedError:
            raise
        except (KeyError, TypeError, ValueError, sqlite3.Error, OSError):
            raise CandidateSeedError('candidate_seed_invalid_parent') from None
    finally:
        os.close(fd)
