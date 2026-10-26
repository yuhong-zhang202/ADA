"""Safe source error positions with software sources and actual offline Graph."""
import copy
import json

import pytest

from ada.adapters.catalog import CatalogSource, canonical
from ada.adapters.source_reference_checks import (
    MAX_ERRORS, MAX_POINTER_BYTES, SourceAccessReferenceError,
    SourceReferenceError, check_source_parameters,
)
from ada.agent.readiness import run
from ada.domain.reference_policy import ANCHORED, LEGACY
from tests.integration.test_gate_a_route import setup, Scripted


class Source:
    ids = frozenset(('left', 'right'))
    def __init__(self, left=None, right=None):
        self.data = {'left': {'rows': [{'id': 1, 'private_unobserved_field': 'DO-NOT-REPORT'}]
                              if left is None else left},
                     'right': {'rows': [{'id': 1}] if right is None else right}}
        self.calls = []
    def check_unchanged(self): self.calls.append('check')
    def read(self, name):
        self.calls.append(('read', name))
        if name not in self.ids: raise PermissionError('source_not_authorized')
        return copy.deepcopy(self.data[name])


def failed(source, tool, params, expected=SourceReferenceError):
    before = canonical(params)
    with pytest.raises(expected) as caught:
        check_source_parameters(source, tool, params)
    assert canonical(params) == before
    error = caught.value
    assert not hasattr(error, 'target')
    encoded = json.dumps(error.reference_errors)
    assert 'DO-NOT-REPORT' not in encoded and 'private_unobserved_field' not in encoded
    assert all(set(r) <= {'code', 'pointer', 'path_bounded'} for r in error.reference_errors)
    return error.reference_errors


@pytest.mark.parametrize('tool,params,pointers', [
    ('inspect_source', {'source': 'left', 'where': {'absent': 7}}, ['/parameters/where/absent']),
    ('inspect_source', {'source': 'left', 'where': {'a/b~c': 7}}, ['/parameters/where/a~1b~0c']),
    ('inspect_source', {'source': 'left', 'where': []}, ['/parameters/where']),
    ('profile_source', {'source': 'left', 'keys': []}, ['/parameters/keys']),
    ('profile_source', {'source': 'left', 'keys': ['absent', 'other']}, ['/parameters/keys/0', '/parameters/keys/1']),
    ('profile_source', {'source': 'left', 'keys': 'id'}, ['/parameters/keys']),
    ('profile_source', {'source': 'left', 'keys': [7]}, ['/parameters/keys/0']),
    ('test_relationship', {'source': 'left', 'target': 'right', 'keys': ['absent', 'other'], 'target_keys': ['missing']},
        ['/parameters/keys/0', '/parameters/keys/1', '/parameters/target_keys/0', '/parameters/target_keys']),
])
def test_each_input_location_is_explicit_and_multiple_errors_are_retained(tool, params, pointers):
    source = Source()
    records = failed(source, tool, params)
    assert [r['pointer'] for r in records] == pointers
    assert source.calls[0] == 'check' and source.calls[1] == ('read', 'left')


@pytest.mark.parametrize('field', ['source', 'target'])
def test_unknown_catalog_selection_preserves_access_blocked(field):
    params = {'source': 'left', 'target': 'right', 'keys': ['id'], 'target_keys': ['id']}
    params[field] = 'not_authorized'
    source = Source()
    records = failed(source, 'test_relationship', params, SourceAccessReferenceError)
    assert records == [{'code': 'source_identifier_not_authorized', 'pointer': '/parameters/' + field}]
    assert ('read', 'not_authorized') in source.calls


@pytest.mark.parametrize('failure', ['frozen', 'revoked'])
def test_original_frozen_or_revoked_source_exception_is_not_reinterpreted(failure):
    source = Source()
    original = ValueError('changed-source') if failure == 'frozen' else PermissionError('revoked-source')
    def deny(*args): raise original
    if failure == 'frozen': source.check_unchanged = deny
    else: source.read = deny
    with pytest.raises(type(original)) as caught:
        check_source_parameters(source, 'profile_source', {'source': 'left', 'keys': ['id']})
    assert caught.value is original and not hasattr(caught.value, 'reference_errors')


def test_empty_inspection_remains_legal_but_key_operations_have_no_valid_rows():
    source = Source(left=[], right=[])
    assert check_source_parameters(source, 'inspect_source', {'source': 'left', 'where': {}}) is None
    failed(source, 'inspect_source', {'source': 'left', 'where': {'id': 1}})
    records = failed(source, 'profile_source', {'source': 'left', 'keys': ['id']})
    assert records == [{'code': 'source_rows_empty_for_keys', 'pointer': '/parameters/source'}]
    records = failed(source, 'test_relationship', {'source': 'left', 'target': 'right',
                                                  'keys': ['id'], 'target_keys': ['id']})
    assert {r['pointer'] for r in records} == {'/parameters/source', '/parameters/target'}


def test_inspect_preserves_first_row_fields_and_sparse_row_short_circuit():
    source = Source(left=[{'id': 1, 'kind': 'a'}, {'id': 2}])
    source.version = 'source-version'
    source.data['left']['version'] = 'table-version'
    params = {'source': 'left', 'where': {'id': 1, 'kind': 'a'}}
    before = CatalogSource.inspect(source, **params)
    assert check_source_parameters(source, 'inspect_source', params) is None
    assert CatalogSource.inspect(source, **params) == before
    assert before['matching_rows'] == 1

    # A missing later-row value actually reached by the predicate remains the
    # original tool's data exception; it is not guessed to be an input error.
    params['where']['id'] = 2
    assert check_source_parameters(source, 'inspect_source', params) is None
    with pytest.raises(KeyError, match='kind'):
        CatalogSource.inspect(source, **params)

    source.data['left']['rows'] = [{'id': 1}, {'id': 2, 'later_only': 'a'}]
    params['where'] = {'later_only': 'a'}
    with pytest.raises(ValueError, match='invalid_filter'):
        CatalogSource.inspect(source, **params)
    assert failed(source, 'inspect_source', params) == [
        {'code': 'source_filter_field_not_present', 'pointer': '/parameters/where/later_only'}]


def test_input_paths_and_error_count_are_bounded_without_becoming_a_pass():
    records = failed(Source(), 'inspect_source', {'source': 'left', 'where': {'超' * 1000: 'VALUE-MUST-NOT-APPEAR'}})
    assert records == [{'code': 'source_filter_field_not_present', 'pointer': '/parameters/where', 'path_bounded': True}]
    records = failed(Source(), 'profile_source', {'source': 'left', 'keys': ['absent'] * 1000})
    assert len(records) == MAX_ERRORS
    assert records[-1] == {'code': 'source_reference_errors_bounded', 'pointer': '/parameters'}
    assert all(len(r['pointer'].encode()) <= MAX_POINTER_BYTES for r in records)


@pytest.mark.parametrize('tool,params', [
    ('inspect_source', {'source': 'left', 'where': {}}),
    ('inspect_source', {'source': 'left', 'where': {'id': 1}}),
    ('profile_source', {'source': 'left', 'keys': ['id']}),
    ('test_relationship', {'source': 'left', 'target': 'right', 'keys': ['id'], 'target_keys': ['id']}),
])
def test_valid_precheck_never_runs_the_tool_or_changes_inputs(tool, params):
    source = Source()
    before = canonical(source.data)
    assert check_source_parameters(source, tool, params) is None
    assert canonical(source.data) == before
    assert source.calls == ['check', ('read', 'left')] + ([('read', 'right')] if tool == 'test_relationship' else [])


@pytest.mark.parametrize('tool,params,pointer', [
    ('inspect_source', {'source': 'orders', 'where': {'absent': 1}}, '/parameters/where/absent'),
    ('profile_source', {'source': 'orders', 'keys': ['absent']}, '/parameters/keys/0'),
    ('test_relationship', {'source': 'orders', 'target': 'inventory', 'keys': ['id'], 'target_keys': []}, '/parameters/target_keys'),
    ('inspect_source', {'source': 'not_authorized', 'where': {}}, '/parameters/source'),
])
@pytest.mark.parametrize('policy', [LEGACY, ANCHORED])
def test_actual_graph_persists_only_new_policy_paths_without_extra_model_owner_or_sandbox(tmp_path, tool, params, pointer, policy):
    source, runner, tools, store, _ = setup(tmp_path)
    class Owner:
        reference_policy = policy
        calls = 0
        def propose(self, *args):
            self.calls += 1
            raise AssertionError('No owner request for a failed source query.')
    class InvalidSource(Scripted):
        reference_policy = policy
        def propose(self, envelope, request_id, requirement_id):
            raw, usage = super().propose(envelope, request_id, requirement_id)
            if int(request_id.split(':')[-1]) == 2:
                value = json.loads(raw); value.update(tool=tool, parameters=params)
                return json.dumps(value), usage
            return raw, usage
    tools.owner_model = Owner(); model = InvalidSource(source)
    try:
        run(source, model, tools, store, {'reference_policy': policy}, pause_after=3)
        state = store.load()
        failures = [e['payload'] for e in store.events() if e['kind'] == 'execution' and not e['payload']['success']]
        assert len(failures) == 1 and failures[0]['tool'] == tool
        if policy == ANCHORED:
            errors = state['last_error']['reference_errors']
            assert pointer in [r['pointer'] for r in errors]
            assert failures[0]['reference_errors'] == errors
        else:
            assert 'reference_errors' not in failures[0] and 'reference_errors' not in state['last_error']
        if params['source'] == 'not_authorized': assert state['last_error']['category'] == 'ACCESS_BLOCKED'
        assert model.calls == 3 and tools.owner_model.calls == 0 and runner.calls == 0
        assert not state.get('approval') and not state.get('artifact')
        assert not any(e['kind'].startswith('contract_repair') for e in store.events())
    finally:
        store.close()


def test_graph_known_source_revocation_remains_original_hard_failure(tmp_path):
    source, runner, tools, store, _ = setup(tmp_path)
    original_read = source.read
    def revoked(name):
        if name == 'orders': raise PermissionError('revoked-source')
        return original_read(name)
    source.read = revoked
    model = Scripted(source); model.reference_policy = ANCHORED
    try:
        result = run(source, model, tools, store, {'reference_policy': ANCHORED}, offline_owner=True)
        assert result['stop_reason'] == 'ACCESS_BLOCKED' and model.calls == 3 and runner.calls == 0
        assert store.load()['last_error'] == {'category': 'ACCESS_BLOCKED', 'tool': 'inspect_source', 'reason': 'revoked-source'}
    finally:
        store.close()
