"""Neutral thin-wire examples: no API, credentials, ledger or evaluation answers."""
import copy
import json
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import digest
from ada.adapters.readiness_schema import action_format, validate_native_schema
from ada.adapters.relation_reasoning import build_payload
from ada.adapters.thin_contract import prepare, expand
from ada.domain.readiness import DataRequirement
from ada.state import relation_reasoning as workflow
from ada.state.relation_budget import configuration
from tests.unit.test_relation_contract_v2 import state, spec, req, plan


def relation(phase='relation_draft'):
    s = state(phase)
    s['relation_plan'] = plan()
    s['relation_critique'] = {'findings': [], 'coverage_note': 'No findings.'}
    if phase != 'relation_draft':
        s['requirements'] = [DataRequirement.parse(req(), ['TASK-A']).record()]
    e = workflow.context(SimpleNamespace(specification=spec()), s)
    return e, build_payload(configuration(160000), e)


def ordinary(phase='investigation', evidence=True):
    e = {'role': 'ada', 'specification': spec(), 'state': {
        'phase': phase, 'requirements_review_required': False,
        'known_evidence': [{'id': 'E1', 'tool': 'inspect_source'}] if evidence else []},
        'observations': [], 'documents': {}}
    return e, {'messages': [{'role': 'system', 'content': 'Full public contract.'}],
               'response_format': action_format(e)}


def test_draft_preserves_every_business_field_and_raw_bytes():
    e, p = relation()
    before = copy.deepcopy((e, p))
    thin, binding = prepare(e, p, request_id='r:ada:0')
    validate_native_schema(thin['response_format']['json_schema']['schema'])
    body = req()
    body['description'] = '中文输入条件，保持原文与空格。 '
    value = {'reason': 'Explain the draft.', 'parameters': {'requirements': [body], 'mappings': []}}
    raw = json.dumps(value, ensure_ascii=False, indent=2)
    expanded = json.loads(expand(raw, binding, e, request_id='r:ada:0'))
    assert expanded == dict(value, tool='draft_related_requirements', evidence_ids=[])
    assert len(expanded['parameters']['requirements'][0]) == 14
    assert raw == json.dumps(value, ensure_ascii=False, indent=2)
    assert (e, p) == before
    assert binding.original_payload_sha256 == digest(p)
    assert binding.wire_payload_sha256 == digest(thin)


def test_only_known_hashes_are_bound_to_original_snapshot():
    e, p = relation('relation_critique')
    thin, binding = prepare(e, p, request_id='r:ada:3')
    props = thin['response_format']['json_schema']['schema']['properties']['parameters']['properties']
    assert 'requirements_sha256' not in props
    value = {'reason': 'Review.', 'parameters': {'critique': {'findings': [], 'coverage_note': 'No findings.'}}}
    out = json.loads(expand(json.dumps(value), binding, e, request_id='r:ada:3'))
    assert out['parameters']['requirements_sha256'] == e['state']['requirements_sha256']
    assert out['parameters']['critique'] == value['parameters']['critique']


@pytest.mark.parametrize('location', ['phase', 'source', 'permissions', 'requirements', 'role', 'request'])
def test_cross_phase_source_state_authority_and_request_reuse_rejected(location):
    e, p = relation()
    _, b = prepare(e, p, request_id='r:ada:0')
    changed = copy.deepcopy(e)
    rid = 'r:ada:0'
    if location == 'phase': changed['state']['phase'] = 'relation_repair'
    if location == 'source': changed['specification']['version'] = 'V2'
    if location == 'permissions': changed['state']['knowledge'] = {'session': 'revoked'}
    if location == 'requirements': changed['state']['requirements'].append(req())
    if location == 'role': changed['role'] = 'planning_owner'
    if location == 'request': rid = 'r:ada:1'
    with pytest.raises(ValueError, match='thin_stale_binding'):
        expand('{}', b, changed, request_id=rid)


@pytest.mark.parametrize('mutation', ['tool', 'evidence', 'hash', 'extra_root', 'extra_parameter', 'extra_business', 'missing_reason'])
def test_model_cannot_supply_hidden_fields_or_extra_keys(mutation):
    phase = 'relation_critique' if mutation == 'hash' else 'relation_draft'
    e, p = relation(phase)
    _, b = prepare(e, p, request_id='r:0')
    params = {'critique': {'findings': [], 'coverage_note': 'No findings.'}} if mutation == 'hash' else {'requirements': [req()], 'mappings': []}
    v = {'reason': 'Reason.', 'parameters': params}
    if mutation == 'tool': v['tool'] = 'draft_related_requirements'
    if mutation == 'evidence': v['evidence_ids'] = []
    if mutation == 'hash': params['requirements_sha256'] = e['state']['requirements_sha256']
    if mutation == 'extra_root': v['accepted'] = True
    if mutation == 'extra_parameter': params['approval'] = True
    if mutation == 'extra_business': params['requirements'][0]['version'] = 'host-only'
    if mutation == 'missing_reason': v.pop('reason')
    with pytest.raises(ValueError): expand(json.dumps(v), b, e, request_id='r:0')


@pytest.mark.parametrize('raw', ['{', '{"reason":"a","reason":"b","parameters":{}}', '{"reason":NaN,"parameters":{}}'])
def test_invalid_json_duplicate_keys_and_non_json_constants_rejected(raw):
    e, p = relation()
    _, b = prepare(e, p, request_id='r:0')
    with pytest.raises(ValueError): expand(raw, b, e, request_id='r:0')


def test_dynamic_tool_and_nonempty_evidence_stay_model_selected():
    e, p = ordinary()
    thin, b = prepare(e, p, request_id='r:0')
    schema = thin['response_format']['json_schema']['schema']
    assert 'anyOf' in schema
    validate_native_schema(schema)
    value = {'tool': 'inspect_source', 'parameters': {'source': 'neutral_catalog', 'where': {}},
             'reason': 'Inspect a source.', 'evidence_ids': ['E1']}
    assert json.loads(expand(json.dumps(value), b, e, request_id='r:0')) == value
    value['parameters']['plan_id'] = 'unexpected'
    with pytest.raises(ValueError): expand(json.dumps(value), b, e, request_id='r:0')


def test_provider_refinements_removed_without_mutating_host_or_reference_semantics():
    e, p = relation('relation_critique')
    thin, _ = prepare(e, p, request_id='r:0')
    def keys(x):
        if isinstance(x, dict):
            for k, v in x.items():
                yield k
                yield from keys(v)
        elif isinstance(x, list):
            for v in x: yield from keys(v)
    assert {'pattern', 'allOf', 'if', 'then', 'not'} & set(keys(p['response_format']))
    assert not {'pattern', 'allOf', 'if', 'then', 'not'} & set(keys(thin['response_format']))
    # N's scalar/list variants remain explicit; relaxation does not invent an
    # O-style null pointer to a whole list or truncate business definitions.
    assert 'anyOf' in set(keys(thin['response_format']))


def test_hash_schema_context_disagreement_is_not_rebound():
    e, p = relation('relation_critique')
    e['state']['requirements_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='thin_hash_binding_mismatch'):
        prepare(e, p, request_id='r:0')


def test_empty_evidence_and_fixed_ordinary_tool_can_be_host_bound():
    e, p = ordinary('discovery', evidence=False)
    _, b = prepare(e, p, request_id='r:0')
    result = json.loads(expand('{"parameters":{},"reason":"Discover."}', b, e, request_id='r:0'))
    assert result == {'parameters': {}, 'reason': 'Discover.', 'tool': 'discover_sources', 'evidence_ids': []}


def test_owner_business_decision_and_authority_fields_are_not_host_generated():
    e = {'role': 'planning_owner', 'specification': {}, 'observations': [],
         'state': {'phase': 'owner', 'requested_scope': 'plan'},
         'documents': {'actor': {'id': 'owner-A'}, 'facts': [{'id': 'document-A'}]}}
    p = {'messages': [{'role': 'system', 'content': 'Public owner contract.'}],
         'response_format': action_format(e)}
    _, binding = prepare(e, p, request_id='r:owner:0')
    value = {'reason': 'Unknown authority.', 'parameters': {
        'actor': 'owner-A', 'scope': 'plan', 'document_ids': ['document-A'],
        'decision': 'unknown', 'explanation': 'The available rule is insufficient.'}}
    out = json.loads(expand(json.dumps(value), binding, e, request_id='r:owner:0'))
    assert out['parameters'] == value['parameters']
    assert out['tool'] == 'owner_response' and out['evidence_ids'] == []
    value['parameters'].pop('decision')
    with pytest.raises(ValueError, match='thin_wire_required'):
        expand(json.dumps(value), binding, e, request_id='r:owner:0')


def test_version_and_request_identity_required():
    e, p = relation()
    for kwargs in ({'request_id': ''}, {'request_id': 'r:0', 'version': 'legacy'}):
        with pytest.raises(ValueError, match='thin_identity_required'): prepare(e, p, **kwargs)
