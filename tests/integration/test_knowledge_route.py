"""Real graph/tools/model adapter, scripted provider transport. No real API."""
import copy
import json
from dataclasses import replace
import pytest
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.state.stage import StageLedger
from tests.integration.test_gate_a_route import setup, requirements, Scripted
from tests.unit.test_gate_a import config, PLAN
from tests.unit.test_knowledge import catalog, document


class RetrievalTransport:
    def __init__(self, source, *, deny_cloud=False, revoke=None):
        self.payloads=[]; self.script=Scripted(source); self.deny_cloud=deny_cloud; self.revoke=revoke

    def post(self, cfg, payload):
        self.payloads.append(copy.deepcopy(payload))
        env=json.loads(payload['messages'][1]['content'])['context']
        state=env['state']; n=len(self.payloads)-1
        refs=[e['id'] for e in state['known_evidence']][-1:]
        if n==0:
            tool,p='search_knowledge',{'query':'policy','offset':0}
        elif n==1:
            matches=env['observations'][-1]['observation']['matches']
            if self.deny_cloud:
                assert not matches
                tool,p='read_knowledge',{'document_id':'private','section_id':'rule','document_sha256':'guess','offset':0}
            else:
                hit=matches[0]
                tool,p='read_knowledge',{'document_id':hit['id'],'section_id':hit['section_id'],
                    'document_sha256':hit['document_sha256'],'offset':0}
        elif n==2:
            observed=env['observations'][-1]['observation']
            assert observed['text'].startswith('Ordinary policy')
            candidate=requirements(); candidate[0]['dependencies']=['not-existing']
            tool,p='check_requirement_structure',{'requirements':candidate,'references':refs}
        elif n==3:
            feedback=env['observations'][-1]['observation']
            assert not feedback['structure_valid'] and not feedback['semantic_acceptance']
            assert feedback['errors'][0]['code']=='dangling_or_self_dependency'
            tool,p='draft_requirements',{'requirements':requirements()}
        else:
            raw,_=self.script.propose(env,f'offline:{n-3}','requirements')
            return {'model':cfg.model_id,'usage':{'prompt_tokens':100,'completion_tokens':100},
                'choices':[{'message':{'content':raw},'finish_reason':'stop'}]}
        if self.revoke is not None:
            self.revoke(n)
        raw=json.dumps({'tool':tool,'parameters':p,'reason':'Synthetic transport chooses a tool based on actual observation',
                        'evidence_ids':refs})
        return {'model':cfg.model_id,'usage':{'prompt_tokens':100,'completion_tokens':100},
            'choices':[{'message':{'content':raw},'finish_reason':'stop'}]}


def wired(tmp_path,monkeypatch,*,private=False,revoke=None):
    source,runner,tools,store,_=setup(tmp_path)
    docs=[document('private' if private else 'policy', 'Ordinary policy with controlled evidence. PRIVATE_SENTINEL' if private else 'Ordinary policy with controlled evidence.')]
    grants={d['id']:{'local_roles':['ada'],'cloud_roles':[] if private else ['ada']} for d in docs}
    knowledge=catalog(tmp_path,docs,grants)
    tools.knowledge=knowledge
    manifest={'knowledge':{'session':knowledge.identity,'max_calls':8}}
    ledger=StageLedger(tmp_path/'isolated-fake-ledger',PLAN); ledger.register_run(store.run_id,manifest)
    transport=RetrievalTransport(source,deny_cloud=private,revoke=revoke)
    monkeypatch.setenv('DASHSCOPE_API_KEY','SYNTHETIC-TEST-ONLY-NO-NETWORK')
    # Current runtime projection ceilings, with only synthetic usage in an isolated
    # test ledger. The original v1 test fixture's 23 KB limit predates this graph.
    cfg=replace(config(),max_input_bytes=60000,max_input_tokens=61440)
    model=StageAccountedModel(ReadinessModel(cfg,transport),ledger,store.run_id,lambda:None)
    return source,runner,tools,store,manifest,ledger,transport,model


def test_retrieval_feedback_revision_and_existing_closed_loop(tmp_path,monkeypatch):
    source,runner,tools,store,manifest,ledger,transport,model=wired(tmp_path,monkeypatch)
    try:
        result=run(source,model,tools,store,manifest,offline_owner=True)
        assert result['after'] and result['after']['passed'],result['stop_reason']
        assert result['requirements'][0]['outcome']=='INCOMPLETE'  # No semantic acceptance from mock.
        events=store.events(); state=store.load()
        assert [e['tool'] for e in state['evidence'][:4]]==[
            'search_knowledge','read_knowledge','check_requirement_structure','draft_requirements']
        assert state['requirements'][0]['dependencies']==[] and state['knowledge_calls']==3
        assert runner.calls==1 and all(e['payload']['allowed'] for e in events if e['kind']=='gate')
        calls=len(transport.payloads)
        assert run(source,model,tools,store,manifest,offline_owner=True)==result
        assert len(transport.payloads)==calls
    finally:
        ledger.close(); store.close()


def test_forbidden_document_never_enters_payload_evidence_or_log(tmp_path,monkeypatch):
    source,runner,tools,store,manifest,ledger,transport,model=wired(tmp_path,monkeypatch,private=True)
    try:
        result=run(source,model,tools,store,manifest,offline_owner=True)
        assert result['stop_reason']=='ACCESS_BLOCKED' and runner.calls==0
        combined=json.dumps([transport.payloads,store.events(),store.load()])
        assert 'PRIVATE_SENTINEL' not in combined and 'Ordinary policy with controlled evidence' not in combined
        assert len(transport.payloads)==2
    finally:
        ledger.close(); store.close()


def test_resume_invalidates_derived_candidates_after_revocation(tmp_path,monkeypatch):
    source,runner,tools,store,manifest,ledger,transport,model=wired(tmp_path,monkeypatch)
    try:
        result=run(source,model,tools,store,manifest,offline_owner=True,pause_after=4)
        assert result['stop_reason']=='PAUSED_CHECKPOINT' and store.load()['requirements']
        grants=json.loads(tools.knowledge.grants_path.read_text())
        grants['documents']['policy']['cloud_roles']=[]
        tools.knowledge.grants_path.write_text(json.dumps(grants))
        calls=len(transport.payloads)
        with pytest.raises(PermissionError,match='knowledge_session_changed'):
            run(source,model,tools,store,manifest,offline_owner=True)
        assert len(transport.payloads)==calls and runner.calls==0
    finally:
        ledger.close(); store.close()


def test_candidate_export_cannot_remove_knowledge_provenance(tmp_path):
    from ada.adapters.catalog import CatalogSource, digest
    from ada.state.control import Reservation
    from ada.state.readiness_seed import CandidateSeedError, load_candidate_seed
    from ada.state.readiness_store import ReadinessStore
    from ada.tools.readiness import ReadinessTools
    from testbed.manufacturing.prepare import prepare
    from tests.unit.test_readiness_seed import PLAN as SEED_PLAN, APPROVED_VALIDATION_SCOPE, SettledFixtureModel
    tmp_path=tmp_path.resolve()
    prepare(tmp_path/'source'); source=CatalogSource(tmp_path/'source'); knowledge=catalog(tmp_path)
    ledger=StageLedger(tmp_path/'ledger',SEED_PLAN); store=ReadinessStore(tmp_path/'runs')
    manifest={'source_manifest':source.manifest,'specification_sha256':digest(source.specification),
        'conditions_sha256':digest(source.conditions),'validation_scope':APPROVED_VALIDATION_SCOPE,
        'clause_drafting':True,'requirement_analysis':True,'requirement_traceability':True,
        'clause_requirement_review':False,'analysis_reference_mode':'field_pointer_v2','plan':SEED_PLAN,
        'knowledge':{'session':knowledge.identity,'max_calls':8}}
    ledger.register_run(store.run_id,manifest)
    class KnowledgeParent(SettledFixtureModel):
        def propose(self,envelope,request_id,requirement_id):
            if not envelope['state']['known_evidence']:
                raw=json.dumps({'tool':'search_knowledge','parameters':{'query':'policy','offset':0},
                    'reason':'Read authorized policy','evidence_ids':[]})
                self.ledger.reserve(request_id,request_id.split(':')[0],requirement_id,'ada',digest(envelope),Reservation(1,1,1))
                self.ledger.settle(request_id,{'input_tokens':1,'output_tokens':1},1,raw)
                return raw,{'input_tokens':1,'output_tokens':1,'fixture':True}
            return super().propose(envelope,request_id,requirement_id)
    try:
        run(source,KnowledgeParent(source,ledger,refine=False,queries=False),
            ReadinessTools(source,None,knowledge=knowledge),store,manifest,offline_owner=True)
        assert store.load()['evidence'][0]['tool']=='search_knowledge'
        parent=store.directory; store.close(); store=None
        grants=json.loads(knowledge.grants_path.read_text())
        grants['documents']['policy']['cloud_roles']=[]
        knowledge.grants_path.write_text(json.dumps(grants))
        with pytest.raises(CandidateSeedError,match='candidate_seed_knowledge_lineage_unsupported'):
            load_candidate_seed(parent,source,ledger,validation_scope=APPROVED_VALIDATION_SCOPE)
    finally:
        ledger.close()
        if store is not None: store.close()
