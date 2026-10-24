"""Real graph/host registry/data checks with explicitly scripted model/review doubles.

These are software safety tests, not real independent semantic acceptance.
"""
import copy
import json
from hashlib import sha256

import pytest

from ada.adapters.catalog import digest
from ada.agent.readiness import run
from ada.domain.acceptance_plan import acceptance_conditions,build_acceptance_candidate
from ada.state import readiness_recovery as recovery
from ada.state.readiness_review import begin_review,complete_review,registered_acceptance_review
from tests.integration.test_gate_a_route import setup,requirements,Scripted


@pytest.fixture
def waiting(tmp_path):
    source,runner,tools,store,_=setup(tmp_path)
    class WithUnknown(Scripted):
        def propose(self,envelope,*args):
            raw,usage=super().propose(envelope,*args);a=json.loads(raw)
            if a['tool'] in {'draft_requirements','refine_requirements'}:
                extra=copy.deepcopy(requirements()[0]);extra.update(id='R3',description='Unresolved future fact in a software fixture')
                a['parameters']['requirements'].append(extra)
            if a['tool']=='align_plan':
                a['parameters']['unresolved']=['Fixture future availability not established']
                a['parameters']['bindings']['R3']=[]
            return json.dumps(a),usage
    model=WithUnknown(source)
    manifest={'recovery_review':recovery.VERSION,'independent_acceptance_required':True,
              'execute_approved_plan':True,'plan':{'max_owner_calls_per_run':2}}
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert result['stop_reason']==recovery.WAITING and runner.calls==0
    assert store.load()['alignments']==0 and not store.load().get('approval')
    yield source,runner,tools,store,model,manifest
    store.close()


def review_record(source,store,status='BLOCKED'):
    task='explicit-scripted-review';recovery.begin(source,store,task)
    candidate=recovery.packet(source,store.load())
    ref=next(e['id'] for e in candidate['evidence'] if e['tool']=='inspect_source')
    u=candidate['proposal']['parameters']['unresolved'][0]
    d={'uncertainty':u,'requirement_ids':['R3'],'status':status,
       'cause':{'BLOCKED':'data_unavailable','UNVERIFIED':'validation_missing','DEFERRED':'authorized_deferral','INVESTIGATING':'pending_investigation'}[status],
       'evidence_ids':[ref],'alternatives_exhausted':status=='BLOCKED',
       'reason':'Explicit test-review double; not real semantic proof.','deferral_event_id':None}
    return {'task_id':task,'candidate_sha256':digest(candidate),'reviewer_kind':'independent_recovery_review',
            'decision':'ALLOW_LOCAL_REPAIR','definitions_complete':True,'findings':[],
            'dispositions':[d],'repair_requirement_ids':['R1'],
            'noninterference':[{'uncertainty':u,'does_not_affect_repair':True,'evidence_ids':[ref],
                'reason':'Explicit software test attestation, not a business conclusion.'}]}


def register(source,store,record):
    raw=json.dumps(record).encode()
    return recovery.complete(source,store,record['task_id'],raw,sha256(raw).hexdigest())


def acceptance(source,store):
    state=store.load()
    mappings=[{'condition_id':c['condition_id'],'check_ids':[] if c['requirement_id']=='R3' else
               [x['id'] for x in source.conditions['checks']],
               'basis_refs':['S1'],'reason':'Scripted check coverage for integration test only.'}
              for c in acceptance_conditions(state['requirements'])]
    candidate=build_acceptance_candidate(source,state['requirements'],state['plan'],mappings)
    begin_review(source,store,candidate,'test-acceptance')
    raw=json.dumps({'task_id':'test-acceptance','candidate_sha256':digest(candidate),
                    'reviewer_kind':'independent_semantic_review','decision':'PASS','findings':[]}).encode()
    complete_review(source,store,'test-acceptance',raw,expected_report_sha256=sha256(raw).hexdigest())


def advance(waiting,record):
    source,runner,tools,store,model,manifest=waiting
    register(source,store,record)
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert result['stop_reason']=='WAITING_INDEPENDENT_ACCEPTANCE_REVIEW' and runner.calls==0
    assert model.calls==10 and store.load()['alignments']==1
    acceptance(source,store)
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert model.calls==10 and runner.calls==1
    assert result['requirements'][0]['outcome']=='FIXED'
    assert not result['deep_scope_ready'] and result['after']['formal_outcome']=='INCOMPLETE'
    assert result['stop_reason']=='PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED'
    replay=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert replay==result and runner.calls==1
    return result


@pytest.mark.parametrize('status',['BLOCKED','UNVERIFIED','INVESTIGATING'])
def test_local_repair_retains_all_uncertainties_and_never_signs_held_pass(waiting,status):
    source,_,_,store,_,_=waiting
    r=advance(waiting,review_record(source,store,status))
    held=next(x for x in r['requirements'] if x['id']=='R3')
    assert held['outcome']==('BLOCKED' if status=='BLOCKED' else 'INCOMPLETE')
    assert held['coverage']=='deep' and held['holds'][0]['kind']==status


def test_authorized_deferral_stays_in_critical_deep_scope(waiting):
    source,_,_,store,_,_=waiting
    req=next(r for r in store.load()['requirements'] if r['id']=='R3')
    auth=recovery.authorize_deferral(source,store,{'requirement_versions':{'R3':req['version']},
        'reason':'Explicit simulated owner authorization fixture','authority_ref':'test:owner-decision',
        'authority_sha256':'a'*64,'removes_from_gate_a':False})
    record=review_record(source,store,'DEFERRED');record['dispositions'][0]['deferral_event_id']=auth
    result=advance(waiting,record)
    assert next(r for r in result['requirements'] if r['id']=='R3')['outcome']=='DEFERRED'


@pytest.mark.parametrize('attack',['fake_blocker','missing_validator','model_error','missing_evidence',
                                  'candidate_evidence','dependency','interference','no_deferral','semantics','changed_proposal'])
def test_invalid_recovery_never_reaches_owner_or_sandbox(waiting,attack):
    source,runner,tools,store,model,manifest=waiting
    record=review_record(source,store)
    d=record['dispositions'][0]
    if attack=='fake_blocker':d['alternatives_exhausted']=False
    elif attack=='missing_validator':d['cause']='validation_missing'
    elif attack=='model_error':d['cause']='model_error'
    elif attack=='missing_evidence':d['evidence_ids']=[]
    elif attack=='candidate_evidence':d['evidence_ids']=[store.load()['evidence'][0]['id']]
    elif attack=='dependency':d['requirement_ids']=['R1']
    elif attack=='interference':record['noninterference'][0]['does_not_affect_repair']=False
    elif attack=='no_deferral':d.update(status='DEFERRED',cause='authorized_deferral')
    elif attack=='semantics':record['definitions_complete']=False
    else:
        state=store.load();state['recovery_request']['parameters']['data_sources'].pop();store.save(state)
    with pytest.raises(ValueError):register(source,store,record)
    assert runner.calls==0 and store.load()['alignments']==0


def test_report_receipt_tamper_stops_before_owner(waiting):
    source,runner,tools,store,model,manifest=waiting
    register(source,store,review_record(source,store))
    event=next(e for e in store.events() if e['kind']=='recovery_review_registered')
    p=event['payload'];p['report_text']=p['report_text'].replace('data_unavailable','validation_missing')
    store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(p),event['id']));store.connection.commit()
    with pytest.raises(ValueError,match='recovery_review_binding'):
        run(source,model,tools,store,manifest,offline_owner=True)
    assert runner.calls==0 and store.load()['alignments']==0


def test_legacy_nonempty_unresolved_still_rejected(waiting):
    source,runner,tools,store,model,manifest=waiting
    state=store.load()
    with pytest.raises(ValueError,match='unresolved_semantics'):
        tools.plan(state['recovery_request']['parameters'],state['requirements'],state['evidence'])


def test_clarification_only_returns_exact_existing_facts(waiting):
    source,runner,tools,store,model,manifest=waiting
    class Owner:
        def propose(self,envelope,*unused):
            assert 'plan' not in envelope['state']
            return json.dumps({'tool':'owner_response','parameters':{'actor':source.rules['actor']['id'],
                'scope':'clarify_documented_rules','document_ids':[source.rules['facts'][0]['id']],
                'decision':'clarified','explanation':'Invented fake rule MUST NOT enter observation'},
                'reason':'test','evidence_ids':[]}),{'offline':True}
    tools.owner_model=Owner();obs=tools.clarify(['Which current rule applies?'],'test-owner')
    assert obs['facts']==source.rules['facts'][:1] and obs['approval'] is False
    assert 'Invented' not in json.dumps(obs)


def test_transitive_unresolved_dependency_cannot_be_repaired(waiting):
    source,_,_,store,_,_=waiting
    state=store.load();state['requirements'][0]['dependencies']=['R2']
    state['requirements'][1]['dependencies']=['R3'];store.save(state)
    with pytest.raises(ValueError,match='recovery_dependency_unresolved'):
        register(source,store,review_record(source,store))


@pytest.mark.parametrize('attack',['missing_event','failed_execution','denied_gate','changed_observation'])
def test_factual_hold_requires_actual_permitted_execution(waiting,attack):
    source,runner,_,store,_,_=waiting
    record=review_record(source,store)
    ref=record['dispositions'][0]['evidence_ids'][0]
    event=next(e for e in store.events() if e['id']==ref)
    if attack=='missing_event':store.connection.execute('DELETE FROM events WHERE id=?',(ref,))
    else:
        if attack=='changed_observation':event['payload']['observation']['forged']='not observed'
        else:
            event=next(e for e in store.events() if e['id']==event['payload']['execution_id'])
            if attack=='failed_execution':event['payload']['success']=False
            else:
                event=next(e for e in store.events() if e['id']==event['payload']['gate_id'])
                event['payload']['allowed']=False
        store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(event['payload']),event['id']))
    store.connection.commit()
    with pytest.raises(ValueError,match='recovery_evidence_'):register(source,store,record)
    assert runner.calls==0 and store.load()['alignments']==0


def test_changed_requirement_invalidates_registered_recovery(waiting):
    source,runner,tools,store,model,manifest=waiting
    register(source,store,review_record(source,store))
    state=store.load();state['requirements'][0]['description']='changed after review';store.save(state)
    with pytest.raises(ValueError,match='recovery_context_changed'):
        run(source,model,tools,store,manifest,offline_owner=True)
    assert runner.calls==0 and store.load()['alignments']==0


def test_recovery_repair_requires_every_acceptance_condition(waiting):
    from ada.domain.acceptance_plan import freeze_acceptance_plan,TrustedReview
    source,_,tools,store,model,manifest=waiting
    register(source,store,review_record(source,store))
    run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    state=store.load()
    mappings=[{'condition_id':c['condition_id'],'check_ids':[],
               'basis_refs':['S1'],'reason':'No validator supplied.'}
              for c in acceptance_conditions(state['requirements'])]
    candidate=build_acceptance_candidate(source,state['requirements'],state['plan'],mappings)
    review=TrustedReview('scripted-review','a'*64,digest(candidate),'test-registration')
    with pytest.raises(ValueError,match='recovery_repair_acceptance_coverage_missing'):
        freeze_acceptance_plan(source,state['requirements'],state['plan'],candidate,review)


def test_recovery_export_rechecks_knowledge_grants(waiting,tmp_path):
    from ada.cli_gate_a_recovery import verify_knowledge
    from ada.adapters.knowledge import KnowledgeCatalog
    from tests.unit.test_knowledge import catalog
    source,_,_,store,_,_=waiting
    k=catalog(tmp_path)
    k=KnowledgeCatalog(k.corpus_path,k.grants_path,role='ada',enterprise='example',as_of=source.manifest['as_of'][:10])
    state=store.load();state['manifest']['knowledge']={'session':k.identity,'max_calls':8}
    with pytest.raises(ValueError,match='recovery_current_knowledge_required'):
        verify_knowledge(source,state,None,None,None)
    verify_knowledge(source,state,k.corpus_path,k.grants_path,'example')
    grants=json.loads(k.grants_path.read_text());grants['documents']['policy']['cloud_roles']=[]
    k.grants_path.write_text(json.dumps(grants))
    with pytest.raises(ValueError,match='recovery_knowledge_changed'):
        verify_knowledge(source,state,k.corpus_path,k.grants_path,'example')


def test_clarification_and_approval_share_owner_limit(tmp_path):
    source,runner,tools,store,_=setup(tmp_path)
    class Clarifying(Scripted):
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1])
            if n in (9,10):
                self.calls+=1
                return json.dumps({'tool':'clarify_rules','parameters':{'questions':['Which documented rule applies?']},
                    'reason':'Need clarification','evidence_ids':[envelope['state']['known_evidence'][-1]['id']]}),{'offline':True}
            return super().propose(envelope,request_id if n<9 else 'offline:9',requirement_id)
    model=Clarifying(source)
    manifest={'recovery_review':recovery.VERSION,'independent_acceptance_required':True,
              'plan':{'max_owner_calls_per_run':2}}
    try:
        result=run(source,model,tools,store,manifest,offline_owner=True)
        assert store.load()['alignments']==2 and runner.calls==0
        assert len([e for e in store.load()['evidence'] if e['tool']=='clarify_rules'])==2
        assert not store.load().get('approval')
        assert result['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM'
    finally:store.close()


def test_clarification_can_honestly_return_unknown_without_citation(waiting):
    source,_,tools,_,_,_=waiting
    class Owner:
        def propose(self,*unused):
            return json.dumps({'tool':'owner_response','parameters':{'actor':source.rules['actor']['id'],
                'scope':'clarify_documented_rules','document_ids':[],'decision':'unknown',
                'explanation':'No matching authorized fact'},'reason':'No evidence','evidence_ids':[]}),{'offline':True}
    tools.owner_model=Owner()
    obs=tools.clarify(['An undocumented future confirmation?'],'scripted:unknown')
    assert obs['decision']=='unknown' and obs['facts']==[] and obs['approval'] is False


def test_clarification_prompt_and_native_schema_have_no_approval_conflict(waiting):
    from ada.adapters.readiness_model import ReadinessModel
    from tests.unit.test_gate_a import config
    source,_,_,_,_,_=waiting
    payload=ReadinessModel(config(),None).project({'role':'planning_owner','specification':{},'observations':[],
        'state':{'questions':['An undocumented fact?'],'requested_scope':'clarify_documented_rules'},
        'documents':{'facts':source.rules['facts'],'actor':source.rules['actor'],'version':source.rules['version']}})
    system=payload['messages'][0]['content']
    assert 'decision is approve' not in system and 'nonempty list' not in system
    assert 'decision is clarified, unknown or deny' in system
    schema=payload['response_format']['json_schema']['schema']['properties']['parameters']['properties']
    assert schema['decision']['enum']==['clarified','unknown','deny']
    assert schema['document_ids']['minItems']==0


def test_owner_denial_cannot_be_used_to_clear_registered_holds(waiting):
    source,runner,tools,store,model,manifest=waiting
    register(source,store,review_record(source,store))
    class Owner:
        calls=0
        def propose(self,*unused):
            self.calls+=1
            return json.dumps({'tool':'owner_response','parameters':{'actor':source.rules['actor']['id'],
                'scope':'approve_sandbox_identity_view','document_ids':[source.rules['facts'][0]['id']],
                'decision':'unknown','explanation':'A scripted nonapproval.'},'reason':'test','evidence_ids':[]}),{'offline':True}
    owner=Owner();tools.owner_model=owner
    original=copy.deepcopy(store.load()['recovery_request'])
    def clear_holds(*unused):
        model.calls+=1
        a=copy.deepcopy(original);a['parameters']['unresolved']=[]
        a['parameters']['bindings']['R3']=[c['id'] for c in source.conditions['checks']]
        return json.dumps(a),{'offline':True}
    model.propose=clear_holds
    run(source,model,tools,store,manifest,acceptance_review=registered_acceptance_review)
    state=store.load()
    assert owner.calls==1 and runner.calls==0 and not state.get('approval')
    assert state['plan']['recovery']['requirement_statuses']=={'R3':'BLOCKED'}
    assert state['last_error']['reason']=='recovery_plan_proposal_changed'


@pytest.mark.parametrize('changed_artifact',[False,True])
def test_interrupted_partial_completion_resumes_without_model_or_effect(waiting,changed_artifact):
    from pathlib import Path
    source,runner,tools,store,model,manifest=waiting
    advance(waiting,review_record(source,store))
    state=store.load();state['done']=False;state['phase']='reporting'
    store.save(state)
    if changed_artifact:Path(state['artifact']['view_path']).unlink()
    calls=model.calls
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert model.calls==calls and runner.calls==1 and store.load()['done']
    assert result['stop_reason']==('SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED' if changed_artifact
                                   else 'PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED')
    if changed_artifact:assert result['requirements'][0]['outcome']!='FIXED'


def test_format_repair_keeps_clarification_tool_authorized(tmp_path,monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.state.stage import StageLedger
    from ada.cli_gate_a import PLAN_V22
    from tests.unit.test_gate_a import config
    monkeypatch.setenv('DASHSCOPE_API_KEY','SYNTHETIC-TEST-NO-NETWORK')
    class Transport:
        calls=0
        def post(self,c,p):
            self.calls+=1
            assert 'clarify_rules' in p['response_format']['json_schema']['schema']['properties']['tool']['enum']
            action={'tool':'clarify_rules','parameters':{'questions':['Which documented rule applies?']}}
            if self.calls==2:action.update(reason='Clarify existing facts only',evidence_ids=['E1'])
            return {'model':c.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                    'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}]}
    ledger=StageLedger(tmp_path/'isolated',PLAN_V22);ledger.register_run('test',{})
    transport=Transport();model=StageAccountedModel(ReadinessModel(config(),transport),ledger,'test',lambda:None)
    envelope={'role':'ada','specification':{},'observations':[],'documents':{},
        'state':{'phase':'investigation','requirements_review_required':False,'recovery_review':recovery.VERSION,
                 'known_evidence':[{'id':'E1','tool':'inspect_source'}]}}
    try:
        raw,usage=model.propose(envelope,'test:ada:0','R')
        assert json.loads(raw)['tool']=='clarify_rules' and transport.calls==2 and ledger.usage()[0]==2
        assert usage['format_repair']['repair_request_id']=='test:ada:0:format:1'
    finally:ledger.close()
