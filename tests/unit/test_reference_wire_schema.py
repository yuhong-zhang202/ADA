"""Actual thin-wire JSON Schema checks, with jsonschema's standard validator."""
import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from ada.adapters.catalog import canonical,digest
from ada.adapters import thin_contract as thin
from ada.adapters.relation_contract_v2 import schema,instructions_for_policy,INSTRUCTIONS
from ada.adapters.relation_reasoning import build_payload
from ada.domain import relation_contract_v2 as c
from ada.domain.readiness import DataRequirement
from ada.domain.reference_policy import ANCHORED,LEGACY
from ada.state.relation_budget import configuration
from ada.state.relation_contract_v2 import context
from scripts.priority_interface_preflight import build,_wire
from tests.unit.test_reference_contract_diagnostics import fixture


def wire_case(action,state,spec):
    envelope=context(SimpleNamespace(specification=spec),state)
    cfg=replace(configuration(120000),credential_ref='env:ADA_REFERENCE_TEST_UNUSED')
    payload=build_payload(cfg,envelope)
    version=state['manifest'].get('reference_policy',LEGACY)
    prepared,binding=thin.prepare(envelope,payload,request_id='neutral:ada:0',reference_policy=version)
    actual=prepared['response_format']['json_schema']['schema']
    Draft202012Validator.check_schema(actual)
    return _wire(action,binding),actual,binding,envelope


@pytest.mark.parametrize('family,expected',[
    ('plan','1ae49bcae249c195012ab810a884be5335d71f969747e143ee411ad79551abac'),
    ('draft','ab14cbe8e27cf5221c51de82363e6514f96daa8753c00d77030b8611981c5ccd'),
    ('critique','44dee395604657351ab65dbff0888bf606bf7a84dab9784b27883c3747837a26'),
    ('repair','b40e74e3be57c202fcf56326eebf21c1582a939f43f01872675c75719f6bc545'),
])
def test_original_four_native_schema_bytes_remain_pinned(family,expected):
    envelope=build('priority-interface-'+family).envelope
    assert digest(schema(envelope))==expected
    envelope['state']['reference_policy']=LEGACY
    assert digest(schema(envelope))==expected
    assert instructions_for_policy()==INSTRUCTIONS


@pytest.mark.parametrize('family',['plan','draft','critique','repair'])
def test_actual_thin_roundtrip_and_standard_schema_accept_every_stage(family):
    action,state,spec=fixture(family);wire,actual,binding,envelope=wire_case(action,state,spec)
    assert Draft202012Validator(actual).is_valid(wire)
    expanded=thin.expand(canonical(wire).decode(),binding,envelope,request_id='neutral:ada:0',reference_policy=ANCHORED)
    assert json.loads(expanded)==vars(action)


def critic_candidates():
    action,state,spec=fixture('critique')
    a={k:v for k,v in state['requirements'][0].items() if k!='version'};a['relationships']=[]
    b=copy.deepcopy(a);b['id']='REQ-B';b['information']=['One','Two','Three'];b['relationships']=['A','B']
    cbody=copy.deepcopy(b);cbody['id']='REQ-C'
    state['requirements']=[DataRequirement.parse(x,{'TASK-A'}).record() for x in (a,b,cbody)]
    action.parameters['requirements_sha256']=digest(state['requirements'])
    return action,state,spec


def test_frozen_critic_wire_and_host_accept_exactly_same_content_triples():
    action,state,spec=critic_candidates();wire,actual,_,_=wire_case(action,state,spec)
    validator=Draft202012Validator(actual)
    for rid in ('REQ-A','REQ-B','REQ-C','UNKNOWN'):
        for field in [*sorted(c.old.FIELDS),'unknown']:
            for index in (None,-1,0,1,2,3,19,True,'0'):
                target={'requirement_id':rid,'field':field,'index':index}
                candidate=copy.deepcopy(wire);candidate['parameters']['critique']['findings'][0]['requirement_targets']=[target]
                try:c.bind_target(target,state['requirements']);expected=True
                except (ValueError,KeyError,TypeError):expected=False
                assert validator.is_valid(candidate)==expected,(rid,field,index)
                try:thin._shape(candidate,actual);thin_valid=True
                except ValueError:thin_valid=False
                assert thin_valid==expected,(rid,field,index)


def test_equal_shapes_group_ids_without_crossing_field_length_domains():
    action,state,spec=critic_candidates();_,actual,_,_=wire_case(action,state,spec)
    findings=actual['properties']['parameters']['properties']['critique']['properties']['findings']
    targets=findings['items']['anyOf'][0]['properties']['requirement_targets']['items']['anyOf']
    assert any(branch['properties']['requirement_id']['enum']==['REQ-B','REQ-C'] for branch in targets)
    assert not any('REQ-A' in branch['properties']['requirement_id']['enum']
                   and 'relationships' in branch['properties']['field']['enum'] for branch in targets)
    assert all('allOf' not in branch and 'not' not in branch for branch in targets)


@pytest.mark.parametrize('kind,anchors,targets,valid',[
    ('missing_relation',['REQ-A'],[],True),('missing_relation',[],[],False),
    ('unsupported_condition',['REQ-A'],[],False),('uncertain',[],[],True),
    ('missing_requirement',[],[],True),('missing_relation',['UNKNOWN'],[],False),
])
def test_anchor_or_content_requirement_is_retained_on_actual_wire(kind,anchors,targets,valid):
    action,state,spec=fixture('critique');item=action.parameters['critique']['findings'][0]
    item.update(kind=kind,requirement_anchors=anchors,requirement_targets=targets)
    wire,actual,_,_=wire_case(action,state,spec)
    assert Draft202012Validator(actual).is_valid(wire)==valid


def test_empty_candidate_uses_zero_length_arrays_and_no_invalid_empty_constructs():
    action,state,spec=fixture('critique');state['requirements']=[]
    action.parameters['requirements_sha256']=digest([])
    issue=action.parameters['critique']['findings'][0];issue.update(requirement_targets=[],requirement_anchors=[])
    wire,actual,_,_=wire_case(action,state,spec)
    assert Draft202012Validator(actual).is_valid(wire)
    def walk(value):
        if isinstance(value,dict):
            assert value.get('enum')!=[] and value.get('anyOf')!=[]
            assert 'not' not in value and type(value.get('items')) is not bool
            for child in value.values():walk(child)
        elif isinstance(value,list):
            for child in value:walk(child)
    walk(actual)
    for field,item in (('requirement_anchors','REQ-A'),('requirement_targets',{'requirement_id':'REQ-A','field':'description','index':None})):
        bad=copy.deepcopy(wire);bad['parameters']['critique']['findings'][0][field]=[item]
        assert not Draft202012Validator(actual).is_valid(bad)


def test_schema_is_detached_and_new_policy_has_explicit_anchor_instructions():
    action,state,spec=critic_candidates();before=canonical([vars(action),state,spec])
    wire_case(action,state,spec)
    assert canonical([vars(action),state,spec])==before
    assert 'requirement_anchors' in instructions_for_policy(ANCHORED)['relation_critique']
    assert 'requirement_anchors' not in INSTRUCTIONS['relation_critique']
