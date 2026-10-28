"""Software-only full route probe: actual files/ledger/graph, scripted LLM/reviews.

--docker selects the existing constrained SandboxRunner. No paid API, evaluator
answers, original project ledger or real provider credential is read. A passing
software receipt is explicitly NOT a Gate A semantic acceptance result.
"""
import argparse
import copy
from dataclasses import asdict,replace
import json
import os
from pathlib import Path
import socket
from hashlib import sha256

from ada.adapters.catalog import CatalogSource,canonical,digest
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import run
from ada.domain.acceptance_plan import acceptance_conditions,build_acceptance_candidate
from ada.state import gate_a_delivery as delivery
from ada.state.readiness_review import begin_review,complete_review,registered_acceptance_review
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools
from scripts.build_requirement_knowledge import build_from_source
from scripts.relation_reasoning_preflight import FixtureModel,requirements
from testbed.manufacturing.prepare import prepare
from tests.integration.test_gate_a_route import OfflineRunner
from tests.unit.test_host_disposition_review import host_note

LABEL='SOFTWARE_FIXTURE_NOT_GATE_A_PASS'


class ProbeAdapter(ReadinessModel):
    """Capture normal inputs for a fake transport; production projector unchanged."""
    def project(self,envelope):
        self.probe_envelope=copy.deepcopy(envelope)
        return super().project(envelope)


class ProbeTransport:
    def __init__(self,source,knowledge):
        self.source=source;self.calls=0;self.roles=[];self.tools=[]
        self.reqs=requirements(source.specification,8,padding=20)
        self.fixture=FixtureModel(source.specification,self.reqs,knowledge,
                                  contract_version='relation-reasoning-v2')
        self.inspected=[];self.refined=False;self.adapter=None

    def post(self,cfg,payload):
        self.calls+=1;e=self.adapter.probe_envelope;s=e['state'];self.roles.append(e['role'])
        if e['role']=='planning_owner':
            action={'tool':'owner_response','parameters':{'actor':e['documents']['actor']['id'],
                'scope':s['requested_scope'],'document_ids':[f['id'] for f in e['documents']['facts']],
                'decision':'approve' if s['requested_scope']=='approve_sandbox_identity_view' else 'clarified',
                'explanation':LABEL},'reason':LABEL,'evidence_ids':[]}
        elif s['phase'].startswith('relation_'):
            self.fixture.envelope=e
            action=json.loads(self.fixture.post(cfg,payload)['choices'][0]['message']['content'])
        else:
            refs=[x['id'] for x in s.get('known_evidence',[])][-1:]
            if s['phase']=='discovery':tool,params='discover_sources',{}
            elif len(self.inspected)<len(self.source.catalog):
                # Fixed neutral software test script, not a proposed runtime investigation path.
                name=self.source.catalog[len(self.inspected)]['id'];self.inspected.append(name)
                tool,params='inspect_source',{'source':name,'where':{}}
            elif not self.refined:
                self.refined=True
                selected=[copy.deepcopy(r) for r in self.reqs if r['coverage']=='deep']
                notes=[host_note(r['id']) for r in selected]
                for note in notes:note['evidence_ids']=refs
                tool,params='refine_requirements',{'requirements':selected,'resolutions':[],
                    'exclusions':[],'condition_reviews':notes}
            else:
                checks=[c['id'] for c in s['discovery']['acceptance_catalog']['checks']]
                tool,params='align_plan',{'questions':[LABEL],
                    'bindings':{r['id']:checks for r in self.reqs if r['coverage']=='deep'},
                    'mapping_source':'identities','data_sources':['orders','inventory','production','quality','dispatch'],
                    'unresolved':[]}
            action={'tool':tool,'parameters':params,'reason':LABEL,'evidence_ids':refs}
        self.tools.append(action['tool'])
        binding=self.adapter._thin_bindings[self.adapter._thin_request_id]
        bound=json.loads(binding.fields_json)
        for key in bound['action']:action.pop(key)
        for key in bound['parameters']:action['parameters'].pop(key)
        return {'model':cfg.model_id,'choices':[{'finish_reason':'stop','message':{
            'content':json.dumps(action,ensure_ascii=False)}}],
            'usage':{'prompt_tokens':100,'completion_tokens':50}}


def fixture_requirement_review(source,store,knowledge,model):
    reader=model.original_request_reader
    packet=delivery.review_packet(source,store,knowledge,reader)
    task='offline-fixture-requirement-review'
    delivery.begin_review(source,store,task,knowledge,reader)
    raw=canonical({'task_id':task,'candidate_sha256':packet['candidate_sha256'],
        'events_sha256':packet['events_sha256'],'reviewer_kind':'independent_semantic_review',
        'decision':'PASS','unresolved':0,'findings':[],'software_fixture':LABEL})
    delivery.complete_review(source,store,task,raw,expected_report_sha256=sha256(raw).hexdigest(),
                             knowledge=knowledge,original_request_reader=reader)


def fixture_acceptance_review(source,store):
    state=store.load();checks=[c['id'] for c in source.conditions['checks']]
    mappings=[{'condition_id':c['condition_id'],'check_ids':checks,
        'basis_refs':['S1'],'reason':LABEL} for c in acceptance_conditions(state['requirements'])]
    candidate=build_acceptance_candidate(source,state['requirements'],state['plan'],mappings)
    task='offline-fixture-coverage-review';begin_review(source,store,candidate,task)
    raw=canonical({'task_id':task,'candidate_sha256':digest(candidate),
        'reviewer_kind':'independent_semantic_review','decision':'PASS','findings':[],
        'software_fixture':LABEL})
    complete_review(source,store,task,raw,expected_report_sha256=sha256(raw).hexdigest())


def probe(output,*,docker=False,failure=None,expected_prefix_calls=11):
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    prepare(output/'environment');source=CatalogSource(output/'environment')
    assert len(source.specification['clauses'])==8
    knowledge_path=output/'knowledge';build_from_source(source,knowledge_path,'gate-a-synthetic')
    grants=json.loads((knowledge_path/'grants.json').read_bytes())
    for item in grants['documents'].values():item['cloud_roles']=['ada']
    (knowledge_path/'grants.json').write_bytes(canonical(grants))
    knowledge=KnowledgeCatalog(knowledge_path/'corpus.json',knowledge_path/'grants.json',
        role='ada',enterprise='gate-a-synthetic',as_of=source.manifest['as_of'][:10],search_mode='lexical-v3')
    if docker:
        from ada.cli_gate_a import runner as docker_runner
        runner=docker_runner(output/'sandbox')
        assert set(runner.environment)<= {'PATH','HOME','USER','LANG','TMPDIR','DOCKER_HOST'}
    else:runner=OfflineRunner(source,output/'artifact')
    cfg=replace(configuration(190000),credential_ref='env:ADA_ZERO_API_PROBE_TOKEN')
    # Test-only ledger: no production stage-history amendment or v30 permission.
    limits={'calls':40,'input_tokens':7600000,'output_tokens':40*cfg.output_reservation_tokens,'cost_micros':40000000}
    ledger_plan={'version':'offline-delivery-combination-only','max_runs':1,
        'unknown_billing_policy':'stop','limits':{s:dict(limits) for s in ('stage','run','requirement')}}
    ledger=StageLedger(output/'temporary-stage',ledger_plan);store=ReadinessStore(output/'runs')
    ledger.register_run(store.run_id,{'model_config':asdict(cfg),'software_fixture':LABEL})
    transport=ProbeTransport(source,knowledge);adapter=ProbeAdapter(cfg,transport)
    adapter.interface_version='thin-contract-v1';transport.adapter=adapter
    model=StageAccountedModel(adapter,ledger,store.run_id,lambda:None)
    tools=ReadinessTools(source,runner,owner_model=model,knowledge=knowledge)
    manifest={'gate_a_delivery':delivery.VERSION,'relation_reasoning':'relation-reasoning-v2',
        'requirement_analysis':True,'requirement_traceability':True,'clause_drafting':True,
        'clause_requirement_review':True,'analysis_reference_mode':'field_pointer_v2',
        'condition_review_mode':'counterexample_host_disposition_v2',
        'reference_delivery':{'version':'reference-delivery-v1','arm':'B','document_id':'analysis-method',
            'document_sha256':digest(knowledge.documents['analysis-method'])},
        'knowledge':{'session':knowledge.identity,'max_calls':3},
        'validation_scope':{'deep_clause_ids':['S1','S2']},'execute_approved_plan':True,
        'independent_acceptance_required':True,'recovery_review':'requirement-recovery-v1',
        'plan':{'max_proposals_per_run':37,'max_tool_calls_per_run':40,'max_owner_calls_per_run':4},
        'software_fixture':LABEL}
    original_connect=socket.socket.connect
    def deny_network(*args,**kwargs):raise AssertionError('probe_network_forbidden')
    socket.socket.connect=deny_network
    os.environ['ADA_ZERO_API_PROBE_TOKEN']='OFFLINE-FAKE-NOT-A-PROVIDER-KEY'
    milestones=[]
    try:
        result=run(source,model,tools,store,manifest,acceptance_review=registered_acceptance_review)
        milestones.append(result['stop_reason'])
        if result['stop_reason']!=delivery.WAITING:raise AssertionError((LABEL,'derivation',result,store.load().get('last_error')))
        assert transport.calls==expected_prefix_calls and transport.roles==['ada']*expected_prefix_calls
        assert not store.load().get('artifact') and not store.load().get('approval')
        fixture_requirement_review(source,store,knowledge,model)
        result=run(source,model,tools,store,manifest,acceptance_review=registered_acceptance_review)
        milestones.append(result['stop_reason'])
        if result['stop_reason']!='WAITING_INDEPENDENT_ACCEPTANCE_REVIEW':
            raise AssertionError((LABEL,'investigation',result,store.load().get('last_error')))
        if failure=='counter_rollback':
            state=store.load();state['tool_calls']=0;store.save(state)
        elif failure=='approval_changed':
            state=store.load();state['approval']['plan_id']='tampered';store.save(state)
        assert transport.roles.count('planning_owner')==1
        assert not store.load().get('artifact')
        fixture_acceptance_review(source,store)
        if failure=='sandbox':
            def failed(*args):raise OSError('offline-sandbox-failure')
            runner.run_tabular=failed
        result=run(source,model,tools,store,manifest,acceptance_review=registered_acceptance_review)
        milestones.append(result['stop_reason'])
        state=store.load();calls=transport.calls
        if failure in {None,'artifact_tamper'}:
            assert result['after']['passed'] and result['artifact'],result
            if failure=='artifact_tamper':
                Path(result['artifact']['view_path']).write_text('invalid artifact')
            replay=run(source,model,tools,store,manifest,acceptance_review=registered_acceptance_review)
            if failure=='artifact_tamper':
                assert replay['stop_reason']=='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
                result=replay
            else:assert replay==result
            assert transport.calls==calls
        source.check_unchanged()
        receipt={'label':LABEL,'real_business_acceptance':False,'api_calls':0,
            'model_and_semantic_review':'explicit software doubles','sandbox':'real Docker' if docker else 'OfflineRunner test double',
            'source_type':type(source).__name__,'specification_clauses':len(source.specification['clauses']),
            'run_id':store.run_id,'milestones':milestones,'fake_transport_calls':calls,
            'ada_proposals':state['model_calls'],'tool_executions':state['tool_calls'],'owner_responses':state['alignments'],
            'ledger_requests':ledger.usage()[0],'artifact':result.get('artifact'),
            'external_data_checks':result.get('after'),'original_source_unchanged':True,
            'stop_reason':result['stop_reason'],'failure_variant':failure}
        (output/'receipt.json').write_bytes(canonical(receipt))
        return receipt
    finally:
        socket.socket.connect=original_connect;os.environ.pop('ADA_ZERO_API_PROBE_TOKEN',None)
        ledger.close();store.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--docker',action='store_true')
    args=parser.parse_args();receipt=probe(args.output,docker=args.docker)
    print(json.dumps({k:receipt[k] for k in ('label','api_calls','sandbox','milestones','fake_transport_calls',
        'ada_proposals','tool_executions','owner_responses','ledger_requests','original_source_unchanged')},ensure_ascii=False))


if __name__=='__main__':main()
