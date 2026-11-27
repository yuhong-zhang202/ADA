"""Lossless wire boundary, frozen replay and correction authority."""
import copy
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest
from ada.adapters import relation_representation as wire
from ada.adapters.catalog import canonical, digest
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.thin_contract import expand_action
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.contract_repair import ContractError, RepairTarget, report_errors
from ada.domain.reference_policy import ANCHORED
from ada.state.relation_budget import configuration
from ada.state.relation_reasoning import context, validate
from tests.unit.test_source_obligations import setup, drafted, spec


def projected(critic=False):
    state, action = setup()
    if critic:
        state = drafted()
    state['manifest'][wire.KEY] = wire.VERSION
    envelope = context(SimpleNamespace(specification=spec()), state)
    model = ReadinessModel(configuration(160000), object())
    model.interface_version = 'thin-contract-v1'
    model.bind_reference_policy(ANCHORED)
    payload, binding = model._thin_projection(envelope, 'test:0')
    return envelope, payload, binding, action


def test_exact_context_and_actions_survive_sqlite_key_order_and_aliases():
    envelope, payload, binding, action = projected()
    content = json.loads(payload['messages'][1]['content'])
    assert wire.restore_context(content) == envelope
    assert 'text_locations' not in content and 'text_dictionary' not in content
    assert wire.input_content(json.loads(canonical(envelope))) == content
    assert binding.wire_payload_sha256 == digest(payload)
    value = vars(action).copy();value.pop('tool');value.pop('evidence_ids')
    raw = canonical(wire.rename_fields(value)).decode()
    assert '"obligations"' in raw and '"conditions"' in raw
    assert expand_action(raw, binding, envelope, request_id='test:0', reference_policy=ANCHORED) == vars(action)


def test_critic_dictionary_contains_exactly_its_allowed_envelope():
    envelope, payload, _, _ = projected(critic=True)
    content = json.loads(payload['messages'][1]['content'])
    assert wire.restore_context(content) == envelope
    assert 'source_obligation_plan' not in envelope['state'] and 'relation_plan' not in envelope['state']
    # Every literal shared value must come from this critic's own envelope.
    values = []
    def visit(v):
        values.append(v)
        if isinstance(v, dict):
            for x in v.values():visit(x)
        elif isinstance(v, list):
            for x in v:visit(x)
    visit(envelope)
    assert all(x in values for x in content.get('shared', []))


@pytest.mark.parametrize('value', [None, 'unknown', False])
def test_explicit_bad_version_never_falls_back(value):
    state, _ = setup();state['manifest'][wire.KEY] = value
    with pytest.raises(ValueError, match='representation_policy_invalid'):validate(state['manifest'])


@pytest.mark.parametrize('field', ['input_encoding','input_sha256','aliases_sha256','version','missing'])
def test_binding_encoding_or_alias_tampering_is_rejected(field):
    envelope, _, binding, action = projected()
    bound = json.loads(binding.fields_json)
    if field == 'missing':bound.pop(wire.KEY)
    else:bound[wire.KEY][field] = 'changed'
    binding = replace(binding, fields_json=canonical(bound).decode())
    value=vars(action).copy();value.pop('tool');value.pop('evidence_ids')
    with pytest.raises(ValueError, match='representation_binding_mismatch'):
        expand_action(canonical(wire.rename_fields(value)).decode(), binding, envelope,
                      request_id='test:0', reference_policy=ANCHORED)


def test_plain_fallback_preserves_literal_reference_markers():
    envelope={'state':{'relation_reasoning':'relation-reasoning-v3'},'data':{'$shared':0}}
    content=wire.input_content(envelope)
    assert content['context_encoding']=='plain' and wire.restore_context(content)==envelope


@pytest.mark.parametrize('index', [-1, True, 1, '0'])
def test_shared_reference_rejects_non_indices_and_out_of_bounds(index):
    with pytest.raises(ValueError, match='reference_invalid'):
        wire.restore_context({'context_encoding':'shared','context':{'$shared':index},'shared':['literal']})


def test_schema_aliases_keep_enum_values_and_reject_key_collision():
    schema={'type':'object','properties':{'required_facts':{'type':'array','items':{'enum':['requirement_id']}}},
            'required':['required_facts'],'additionalProperties':False}
    renamed=wire.wire_schema(schema)
    assert renamed['required']==['required']
    assert renamed['properties']['required']['items']['enum']==['requirement_id']
    with pytest.raises(ValueError,match='alias_collision'):
        wire.rename_fields({'requirement_id':'one','requirement':'two'})


def test_short_reference_correction_has_same_authority_and_exact_leaf():
    schema={'type':'object','properties':{'requirement':{'enum':['R1','R2']}},'required':['requirement']}
    report=diagnose({'requirement':'ABSENT'},schema,reference_policy=ANCHORED,representation=wire.VERSION)
    assert report.errors[0].target==RepairTarget(('requirement',),'reference',('R1','R2'))
    envelope,_,binding,_=projected()
    path=('parameters','source_reviews',0,'requirement_targets',0,'requirement_id')
    error=ContractError(path,'reference_unknown','Exact target only.','reference',RepairTarget(path,'reference',('R1',)))
    mapped=wire.wire_diagnostics(report_errors([error]),None,binding)
    assert mapped.errors[0].path==('parameters','source_reviews',0,'req_targets',0,'requirement')
    assert mapped.errors[0].target.values==('R1',)


@pytest.mark.parametrize('defect',['long_key','duplicate','unknown'])
def test_wire_rejects_ambiguous_or_unpublished_keys(defect):
    envelope,_,binding,action=projected()
    value=vars(action).copy();value.pop('tool');value.pop('evidence_ids')
    short=wire.rename_fields(value)
    if defect=='long_key':short['parameters']['source_obligations']=short['parameters'].pop('obligations')
    if defect=='unknown':short['parameters']['other']=[]
    raw=canonical(short).decode()
    if defect=='duplicate':raw=raw.replace('"reason":', '"reason":"duplicate","reason":',1)
    with pytest.raises(ValueError):
        expand_action(raw,binding,envelope,request_id='test:0',reference_policy=ANCHORED)
