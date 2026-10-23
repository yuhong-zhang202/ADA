import json
"""Offline compatibility with the provider's documented strict-schema subset."""
from urllib.error import HTTPError

import pytest

from ada.adapters.cloud import HTTPSJSONTransport,ModelCallError
from ada.adapters.readiness_schema import action_format,validate_native_schema
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.cli_gate_a import PLAN_V22 as PLAN
from ada.state.stage import StageLedger
from tests.unit.test_gate_a import config


@pytest.mark.parametrize('phase',['requirement_analysis','requirements','requirement_review','discovery','investigation','validating'])
@pytest.mark.parametrize('review',[False,True])
def test_every_emitted_schema_uses_supported_keywords(phase,review):
    envelope={'role':'ada','state':{'phase':phase,'clause_drafting':True,'condition_review_required':review,
        'requirement_traceability_required':True,'analysis_reference_mode':'field_pointer_v2',
        'current_clause':{'id':'X'},'review_clause':{'id':'X'},'validation_scope':{'deep_clause_ids':['X']},
        'known_evidence':[{'id':'E1','tool':'inspect_source'}]}}
    validate_native_schema(action_format(envelope)['json_schema']['schema'])


def test_owner_schema_and_literal_business_field_names_are_not_schema_keywords():
    validate_native_schema(action_format({'role':'planning_owner','state':{}})['json_schema']['schema'])
    validate_native_schema({'type':'object','properties':{'uniqueItems':{'type':'string'}},
        'const':{'uniqueItems':True}})


@pytest.mark.parametrize('keyword',['uniqueItems','contains','minContains','maxContains','additionalItems','multipleOf','patternProperties','propertyNames'])
def test_documented_400_keywords_are_rejected_at_nested_schema_nodes(keyword):
    with pytest.raises(ModelCallError,match='unsupported_native_schema'):
        validate_native_schema({'type':'object','properties':{'field':{keyword:True}}})


def test_schema_failure_stops_before_authorization_reservation_or_transport(tmp_path,monkeypatch):
    import ada.adapters.readiness_schema as schemas
    original=schemas.action_format
    def incompatible(envelope):
        result=original(envelope)
        result['json_schema']['schema']['properties']['evidence_ids']['uniqueItems']=True
        return result
    monkeypatch.setattr(schemas,'action_format',incompatible)
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class NeverSend:
        def post(self,*args):pytest.fail('unsupported schema reached transport')
    def no_authority_call():pytest.fail('schema must fail before paid request preparation')
    ledger=StageLedger(tmp_path,PLAN);ledger.register_run('test',{})
    model=StageAccountedModel(ReadinessModel(config(),NeverSend()),ledger,'test',no_authority_call)
    with pytest.raises(ModelCallError,match='unsupported_native_schema'):
        model.propose({'role':'ada','specification':{},'documents':{},'observations':[],
                       'state':{'phase':'requirement_review','condition_review_required':True}},'test:0','R')
    assert ledger.usage()==(0,0,0,0) and ledger.request('test:0') is None
    ledger.close()


@pytest.mark.parametrize('status',[400,401,403,429,500,503])
def test_http_status_retained_without_response_body_headers_or_message(monkeypatch,status):
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-KEY-FOR-TEST-ONLY')
    class BodyMustNotBeRead:
        def read(self,*args):pytest.fail('raw error body was read')
        def close(self):pass
    class Opener:
        def open(self,*args,**kwargs):
            raise HTTPError(config().endpoint,status,'FAKE-KEY-FOR-TEST-ONLY',{'secret':'FAKE-KEY-FOR-TEST-ONLY'},BodyMustNotBeRead())
    monkeypatch.setattr('ada.adapters.cloud.build_opener',lambda *args:Opener())
    with pytest.raises(ModelCallError) as caught:
        HTTPSJSONTransport().post(config(),{})
    assert caught.value.http_status==status and 'FAKE-KEY' not in str(caught.value)
    assert set(vars(caught.value))=={'category','http_status'}


def test_http_failure_persists_safe_status_in_run_event(tmp_path):
    from ada.agent.readiness import run
    from tests.integration.test_gate_a_route import setup
    source,runner,tools,store,_=setup(tmp_path)
    class FailingModel:
        def propose(self,*args):raise ModelCallError('http_failure',http_status=400)
    result=run(source,FailingModel(),tools,store,{},offline_owner=True)
    errors=[e['payload'] for e in store.events() if e['kind']=='model_error']
    assert errors==[{'category':'INCOMPLETE_MODEL_http_failure','http_status':400}]
    assert result['after'] is None and runner.calls==0
    store.close()


@pytest.mark.parametrize('status',[None,True,400.0,'400',0,999])
def test_non_numeric_or_out_of_range_status_is_not_persistable(status):
    assert ModelCallError('http_failure',http_status=status).http_status is None


def test_projection_digest_stable_after_sorted_checkpoint_reload():
    from ada.adapters.catalog import digest
    envelope={'role':'ada','specification':{'title':'Generic operation','version':'v1'},'documents':{},
        'observations':[],'state':{'phase':'requirement_review','requirements':[
            {'id':'R','capability':'Observe input','information':['fact'],'description':'Input before decision'}],
            'known_evidence':[],'condition_review_required':True}}
    reloaded=json.loads(json.dumps(envelope,sort_keys=True))
    model=ReadinessModel(config(),None)
    assert digest(model.project(envelope))==digest(model.project(reloaded))


def test_settled_request_replays_without_transport_after_key_order_changes(tmp_path,monkeypatch):
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Transport:
        calls=0
        def post(self,cfg,payload):
            self.calls+=1
            return {'model':cfg.model_id,'choices':[{'finish_reason':'stop','message':{
                'content':json.dumps({'tool':'discover_sources','parameters':{},'reason':'Read catalog','evidence_ids':[]})}}],
                'usage':{'prompt_tokens':100,'completion_tokens':50}}
    envelope={'role':'ada','specification':{'title':'A generic task','version':'v1'},'documents':{},
        'observations':[],'state':{'phase':'discovery','requirements':[{'id':'R','description':'Input','capability':'Read'}]}}
    transport=Transport();ledger=StageLedger(tmp_path,PLAN);ledger.register_run('run',{})
    model=StageAccountedModel(ReadinessModel(config(),transport),ledger,'run',lambda:None)
    first,_=model.propose(envelope,'request','R');usage=ledger.usage();ledger.close()
    ledger=StageLedger(tmp_path,PLAN)
    model=StageAccountedModel(ReadinessModel(config(),transport),ledger,'run',lambda:None)
    replay,replay_usage=model.propose(json.loads(json.dumps(envelope,sort_keys=True)),'request','R')
    assert first==replay and replay_usage['replayed'] and transport.calls==1
    assert ledger.usage()==usage
    ledger.close()
