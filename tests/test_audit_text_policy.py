"""Versioned audit prose: temporary ledgers and neutral fixtures, no API traffic."""
import copy
from dataclasses import asdict
import json

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.adapters.thin_contract import expand
from ada.domain.action_audit import (LEGACY, SEPARATED, audit_metadata, policy_from_manifest)
from ada.domain.contracts import Action
from tests.unit.test_gate_a import config
from tests.unit.test_thin_model_adapter import envelope, Transport
from tests.unit.test_thin_contract import relation
from ada.cli_gate_a import PLAN_V22
from ada.state.stage import StageLedger


def action(reason):
    return {'tool':'discover_sources','parameters':{},'reason':reason,'evidence_ids':[]}


@pytest.mark.parametrize('length', [599,600,601,718,3000])
@pytest.mark.parametrize('character', ['a','字'])
def test_only_new_policy_accepts_long_prose_with_exact_audit(length,character):
    value=action(character*length);before=copy.deepcopy(value)
    if length>600:
        with pytest.raises(ValueError,match='invalid action reason'):Action.parse(value)
    else:assert vars(Action.parse(value))==value
    assert vars(Action.parse(value,audit_policy=SEPARATED))==before
    meta=audit_metadata(value,SEPARATED)
    assert len(meta['audit_warnings'])==int(length>600)
    if length>600:assert meta['audit_warnings'][0]['characters']==length
    assert value==before and audit_metadata(value,LEGACY)=={}


@pytest.mark.parametrize('reason', ['', ' \n\t', None, 4, [], {}])
def test_new_policy_rejects_blank_or_wrong_type(reason):
    with pytest.raises(ValueError):Action.parse(action(reason),audit_policy=SEPARATED)


def test_legacy_empty_behavior_and_policy_selection_are_not_rewritten():
    assert Action.parse(action('')).reason==''
    assert Action.parse(action(' \n')).reason==' \n'
    assert policy_from_manifest({})==LEGACY
    for value in (None,False,{},'unexpected'):
        with pytest.raises(ValueError):policy_from_manifest({'audit_policy':value})
    with pytest.raises(ValueError):Action.parse(dict(action('ok'),audit_policy=SEPARATED),audit_policy=SEPARATED)


def adapter(policy=LEGACY,transport=None):
    value=ReadinessModel(config(),transport)
    value.interface_version='thin-contract-v1'
    value.bind_audit_policy(policy)
    value.bind_thin_request('run:ada:0')
    return value


@pytest.mark.parametrize('phase',['relation_plan','relation_draft','relation_critique','relation_repair'])
def test_legacy_full_projection_and_new_business_schema_are_exact(phase):
    e,_=relation(phase)
    old=adapter();old_payload=old._project_full(e,thin=True)
    assert old_payload==old._project_full_legacy(e,thin=True)
    new=adapter(SEPARATED);new_payload=new._project_full(e,thin=True)
    a=copy.deepcopy(old_payload['response_format']['json_schema']['schema'])
    b=copy.deepcopy(new_payload['response_format']['json_schema']['schema'])
    a['properties']['reason'].pop('maxLength')
    assert a==b
    assert 'Host audit policy action-audit-v2' in new_payload['messages'][0]['content']
    assert 'audit_policy' not in e['state']


def test_long_reason_survives_thin_roundtrip_and_cannot_select_its_policy():
    a=adapter(SEPARATED);e=envelope();a.project(e);b=a._thin_bindings['run:ada:0']
    raw=json.dumps({'reason':'原文 '*1000,'parameters':{}},ensure_ascii=False)
    value=json.loads(expand(raw,b,e,request_id='run:ada:0',audit_policy=SEPARATED))
    assert value['reason']==json.loads(raw)['reason']
    assert json.loads(b.fields_json)['audit_policy']==SEPARATED
    with pytest.raises(ValueError,match='audit_policy_mismatch'):
        expand(raw,b,e,request_id='run:ada:0')
    with pytest.raises(ModelCallError,match='rebind_denied'):a.bind_audit_policy(LEGACY)
    bad=json.loads(raw);bad['audit_policy']=SEPARATED
    with pytest.raises(ValueError):expand(json.dumps(bad),b,e,request_id='run:ada:0',audit_policy=SEPARATED)


@pytest.mark.parametrize('bad', ['nested_length','missing_field','extra_field','blank','duplicate_key'])
def test_long_audit_text_never_hides_business_shape_errors(bad):
    e,_=relation('relation_critique');a=adapter(SEPARATED);a._thin_projection(e,'r')
    _,b=a._thin_projection(e,'r')
    value={'reason':'Audit '*150,'parameters':{'critique':{'findings':[],'coverage_note':'No findings.'}}}
    if bad=='nested_length':value['parameters']['critique']['coverage_note']='x'*2000
    if bad=='missing_field':del value['parameters']['critique']['coverage_note']
    if bad=='extra_field':value['parameters']['approval']=True
    if bad=='blank':value['reason']=' \n '
    raw=json.dumps(value)
    if bad=='duplicate_key':raw=raw[:-1]+',"reason":"replacement"}'
    with pytest.raises(ValueError):expand(raw,b,e,request_id='r',audit_policy=SEPARATED)


@pytest.mark.parametrize('thin',[False,True])
def test_settled_replay_keeps_version_full_text_and_zero_extra_sends(tmp_path,monkeypatch,thin):
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    cfg=config();manifest={'model_config':asdict(cfg),'audit_policy':SEPARATED}
    ledger=StageLedger(tmp_path,PLAN_V22);ledger.register_run('run',manifest)
    value=action('Audit文字'*180)
    if thin:value={k:v for k,v in value.items() if k not in ('tool','evidence_ids')}
    raw=json.dumps(value,ensure_ascii=False);t=Transport(raw)
    a=ReadinessModel(cfg,t);a.bind_audit_policy(SEPARATED)
    if thin:a.interface_version='thin-contract-v1'
    m=StageAccountedModel(a,ledger,'run',lambda:None)
    try:
        host,usage=m.propose(envelope(),'run:ada:0','R')
        assert json.loads(host)['reason']==value['reason']
        assert usage['audit_policy']==SEPARATED and len(usage['audit_warnings'])==1
        before=ledger.request('run:ada:0')
        original=m.original_request_reader('run:ada:0',envelope())
        assert original['host_interpretation']['audit_warnings']==usage['audit_warnings']
        assert original['host_interpretation']['audit_policy']==SEPARATED
        assert original['response']==raw and ledger.request('run:ada:0')==before
        again,_=m.propose(envelope(),'run:ada:0','R')
        assert again==host and t.calls==1
        fresh=ReadinessModel(cfg,t)
        if thin:fresh.interface_version='thin-contract-v1'
        mismatch=StageAccountedModel(fresh,ledger,'run',lambda:None)
        with pytest.raises(ModelCallError,match='policy_mismatch'):
            mismatch.original_request_reader('run:ada:0',envelope())
        assert t.calls==1
    finally:ledger.close()


@pytest.mark.parametrize('tamper',['missing','unknown','wrong_model'])
def test_run_policy_mismatch_stops_before_reservation(tmp_path,monkeypatch,tamper):
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    manifest={'audit_policy':SEPARATED}
    if tamper=='missing':manifest={}
    if tamper=='unknown':manifest={'audit_policy':'unapproved'}
    ledger=StageLedger(tmp_path,PLAN_V22);ledger.register_run('run',manifest)
    t=Transport('{}');a=adapter(LEGACY if tamper=='wrong_model' else SEPARATED,t)
    m=StageAccountedModel(a,ledger,'run',lambda:None)
    try:
        with pytest.raises(ModelCallError):m.propose(envelope(),'run:ada:0','R')
        assert t.calls==0 and ledger.usage()[0]==0
    finally:ledger.close()


def test_legacy_nonthin_host_response_remains_an_unparsed_passthrough(tmp_path):
    ledger=StageLedger(tmp_path,PLAN_V22);ledger.register_run('run',{})
    m=StageAccountedModel(ReadinessModel(config(),None),ledger,'run',lambda:None)
    usage={'input_tokens':1,'output_tokens':2,'legacy_marker':True}
    try:
        raw,result=m._host_response('{',usage,envelope(),'run:ada:0')
        assert raw=='{' and result is usage
    finally:ledger.close()


def test_new_dynamic_schema_exposes_existing_clarification_and_join_limits():
    e=envelope();e['state'].update(phase='investigation',requirements_review_required=False,
                                 recovery_review=True,known_evidence=[])
    old=adapter()._project_full(e,thin=True)
    new=adapter(SEPARATED)._project_full(e,thin=True)
    def parameters(payload,name):
        schema=payload['response_format']['json_schema']['schema']
        return next(x['then']['properties']['parameters']['properties'] for x in schema['allOf']
                    if x['if']['properties']['tool']['const']==name)
    assert 'maxItems' not in parameters(old,'clarify_rules')['questions']
    q=parameters(new,'clarify_rules')['questions']
    assert q['minItems']==1 and q['maxItems']==20 and q['items']['maxLength']==800
    for key in ('keys','target_keys'):
        assert parameters(new,'test_relationship')[key]['minItems']==1
        assert 'minItems' not in parameters(old,'test_relationship')[key]


def test_owner_native_and_thin_schemas_use_the_same_new_policy():
    e={'role':'planning_owner','specification':{},'observations':[],
       'state':{'requested_scope':'plan'},'documents':{'actor':{'id':'owner-A'},'facts':[{'id':'DOC-A'}]}}
    a=adapter(SEPARATED);payload=a.project(e)
    schema=payload['response_format']['json_schema']['schema']
    assert json.loads(payload['messages'][1]['content'])['response_schema']==schema
    assert 'maxLength' not in schema['properties']['reason']
    value={'reason':'Audit '*200,'parameters':{'actor':'owner-A','scope':'plan','document_ids':['DOC-A'],
                                            'decision':'unknown','explanation':'Uncertain.'}}
    decoded=json.loads(expand(json.dumps(value),a._thin_bindings['run:ada:0'],e,
                              request_id='run:ada:0',audit_policy=SEPARATED))
    assert decoded['parameters']==value['parameters'] and decoded['reason']==value['reason']


@pytest.mark.parametrize('thin',[False,True])
@pytest.mark.parametrize('size',[65536,65537])
def test_raw_response_resource_limit_is_independent_of_audit_length(thin,size):
    value=action('')
    if thin:value={k:v for k,v in value.items() if k not in ('tool','evidence_ids')}
    framing=len(json.dumps(value))
    value['reason']='a'*(size-framing)
    raw=json.dumps(value);assert len(raw)==size
    t=Transport(raw);a=ReadinessModel(config(),t);a.bind_audit_policy(SEPARATED)
    if thin:a.interface_version='thin-contract-v1';a.bind_thin_request('r')
    payload=a.project(envelope());response,usage=a.propose_projected(payload)
    assert t.calls==1
    if size==65536:assert response==raw and 'error' not in usage
    else:assert usage['error']=='invalid_proposal'


def test_changing_policy_after_old_binding_cannot_send_old_payload_as_new():
    t=Transport('{}');a=ReadinessModel(config(),t);a.interface_version='thin-contract-v1'
    a.bind_thin_request('r');payload=a.project(envelope())
    a.bind_audit_policy(SEPARATED)
    with pytest.raises(ModelCallError,match='thin_audit_policy_mismatch'):a.propose_projected(payload)
    assert t.calls==0


@pytest.mark.parametrize('family',['plan','draft','critique','repair','investigation','owner'])
def test_audit_prose_changes_neither_phase_transition_nor_authority(family):
    from scripts import priority_interface_preflight as probe
    from tests.integration.test_priority_interface_preflight import action_for
    from ada.state import relation_contract_v2 as transitions
    from ada.policies.readiness import check
    unit='priority-interface-'+family;c=probe.build(unit,audit_policy=SEPARATED)
    short=action_for(unit);long=copy.deepcopy(short);long.reason='Audit only. '*100
    before=digest({'source':c.source._contents(),'envelope':c.envelope,'state':c.host_state})
    assert c.check(short,c.envelope)==c.check(long,c.envelope)
    assert c.check(long,c.envelope)['errors']==[]
    if family in {'plan','draft','critique','repair'}:
        a,b=copy.deepcopy(c.host_state),copy.deepcopy(c.host_state)
        assert check(short,a)==check(long,b)
        transitions.apply(a,short,c.source.specification)
        transitions.apply(b,long,c.source.specification)
        assert a==b
    elif family=='owner':
        assert probe._owner_check(short,c.source,c.envelope,SEPARATED)==probe._owner_check(long,c.source,c.envelope,SEPARATED)
    else:
        assert check(short,c.host_state)==check(long,c.host_state)
        assert c.source.inspect(**short.parameters)==c.source.inspect(**long.parameters)
    assert digest({'source':c.source._contents(),'envelope':c.envelope,'state':c.host_state})==before
    assert digest(vars(short))!=digest(vars(long))


@pytest.mark.parametrize('family',['plan','draft','critique','repair','investigation','owner'])
def test_long_reason_cannot_mask_wrong_reference_or_scope(family):
    from scripts import priority_interface_preflight as probe
    from tests.integration.test_priority_interface_preflight import action_for
    unit='priority-interface-'+family;c=probe.build(unit,audit_policy=SEPARATED)
    value=action_for(unit);value.reason='Audit only. '*100;p=value.parameters
    if family=='plan':p['plan']['operations'][0]['basis']['source_ids']=['NO-SUCH-SOURCE']
    elif family=='draft':p['requirements'][0]['dependencies']=['NO-SUCH-REQ']
    elif family=='critique':p['requirements_sha256']='0'*64
    elif family=='repair':p['dispositions'][0]['issue_id']='NO-SUCH-ISSUE'
    elif family=='investigation':p['source']='private_source'
    else:p['scope']='write_source'
    assert c.check(value,c.envelope)['errors']
