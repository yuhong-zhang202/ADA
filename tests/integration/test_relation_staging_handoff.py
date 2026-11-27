"""Real graph/ledger/provider adapter with a neutral zero-network transport."""
import copy
import json

import pytest

from ada.adapters.catalog import digest
from ada.agent.readiness import run, validate_correction_candidate
from ada.domain.contracts import Action
from ada.domain.reference_policy import ANCHORED
from ada.domain import relation_staging as contract
from ada.state import gate_a_delivery as delivery, relation_reasoning
from ada.state.priority_delivery_runtime import _unit
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_mapping_representation_handoff import mapping_case, reopen
from tests.integration.test_reference_policy_handoff import anchor_action


def build(mapping_case, **kwargs):
    transform=kwargs.pop('transform',None)
    def change(action,envelope):
        anchor_action(action,envelope)
        if transform:transform(action,envelope)
    return mapping_case(relation_version=contract.VERSION, reference_policy=ANCHORED,
                        action_transform=change, **kwargs)


def test_split_candidate_keeps_pending_content_and_same_run_resume(mapping_case):
    def revise(action,envelope):
        if action['tool']=='repair_relations':
            item={k:v for k,v in envelope['state']['requirements'][0].items() if k!='version'}
            item['description']+=' Explicit content revision.'
            action['parameters']['updates']=[item]
    c=build(mapping_case,pause_after=11,transform=revise)
    before=c.case.store.load()
    assert before['phase']=='relation_mapping' and before['model_calls']==11
    assert before['requirements']!=before['relation_staging']['requirements']
    assert not before.get('delivery_review') and not before.get('approval')
    assert before['relation_staging']['formal_acceptance'] is False
    original_raw=list(c.transport.raw);usage=c.ledger.usage()
    reopen(c,readonly=False)
    result=run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)
    assert result['stop_reason']==delivery.WAITING
    state=c.case.store.load()
    assert c.transport.raw[:11]==original_raw and c.ledger.usage()[0]==usage[0]+1
    assert state['requirements']==before['relation_staging']['requirements']
    assert state['relation_plan']==before['relation_staging']['plan']
    assert [m['item_id'] for m in state['relation_mappings']]==before['relation_staging']['slots']
    assert state['relation_staging']==before['relation_staging']
    packet=delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)
    assert packet['candidate']['relation_lineage']['relation_staging']==state['relation_staging']
    reopen(c,readonly=True)
    tables=list(c.ledger.db.iterdump())
    assert delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)==packet
    assert list(c.ledger.db.iterdump())==tables


def test_all_six_stages_use_thin_binding_and_exact_raw_replay(mapping_case):
    c=build(mapping_case)
    assert c.result['stop_reason']==delivery.WAITING,c.result
    assert c.transport.calls==['relation_plan']+['relation_draft']*8+['relation_critique','relation_repair','relation_mapping']
    for i,p in enumerate(e['payload'] for e in c.case.store.events() if e['kind']=='model_response'):
        row=c.model.original_request_reader(p['request_id'],p['envelope'])
        assert c.ledger.request(p['request_id'])['response']==c.transport.raw[i]
        if i==11:
            assert 'staged_sha256' not in json.loads(c.transport.raw[i])['parameters']
            assert json.loads(row['host_interpretation']['raw'])['parameters']['staged_sha256']==c.case.store.load()['relation_staging']['sha256']
    delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)
    calls=len(c.transport.calls)
    assert run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)['stop_reason']==delivery.WAITING
    assert len(c.transport.calls)==calls


@pytest.mark.parametrize('field',['slots','requirements','plan','source_version','manifest','method_reference'])
def test_mutated_stage_cannot_resume_or_refresh_its_own_hash(mapping_case,field):
    c=build(mapping_case,pause_after=11);state=c.case.store.load()
    if field=='slots':state['relation_staging']['slots'].reverse()
    elif field=='requirements':state['relation_staging'][field][0]['description']+=' altered'
    elif field=='plan':state['relation_staging'][field]['operations'][0]['description']='altered'
    elif field=='source_version':state[field]='different-source'
    elif field=='manifest':state[field]['knowledge']['max_calls']+=1
    else:state[field]['title']+=' altered'
    body={k:v for k,v in state['relation_staging'].items() if k!='sha256'}
    state['relation_staging']['sha256']=digest(body)
    with pytest.raises((ValueError,KeyError)):
        contract.verify_stage(state,c.case.source.specification)
    with pytest.raises(ValueError):
        delivery._replay(c.case.source,state,c.case.store.events(),c.model.original_request_reader,require_complete=False)


@pytest.mark.parametrize('defect',['extra','missing','unknown','empty','duplicate','wrong_direction','old_hash','empty_field'])
def test_invalid_slots_are_rejected_without_committing_candidate(mapping_case,defect):
    c=build(mapping_case,pause_after=11);state=c.case.store.load();frozen=copy.deepcopy(state)
    staged=state['relation_staging'];rid=staged['requirements'][0]['id']
    p={'staged_sha256':staged['sha256'],'selections':[[{'requirement_id':rid,'field':'description','index':None}] for _ in staged['slots']]}
    if defect=='extra':p['selections'].append(copy.deepcopy(p['selections'][0]))
    elif defect=='missing':p['selections'].pop()
    elif defect=='unknown':p['selections'][0][0]['requirement_id']='ABSENT'
    elif defect=='empty':p['selections'][0]=[]
    elif defect=='duplicate':p['selections'][0]*=2
    elif defect=='wrong_direction':p['selections'][0][0]['requirement_id']=staged['slots'][0]
    elif defect=='old_hash':p['staged_sha256']='0'*64
    else:
        req=next(r for r in staged['requirements'] if not r['dependencies'])
        p['selections'][0]=[{'requirement_id':req['id'],'field':'dependencies','index':0}]
    action=Action('select_relation_targets',p,'Validate explicit selections.',[])
    with pytest.raises(ValueError):relation_reasoning.apply(state,action,c.case.source.specification)
    assert state==frozen
    report=validate_correction_candidate(vars(action),state,c.case.source.specification,source=c.case.source)
    assert report.errors or report.skipped_checks


def test_staged_route_never_uses_existing_paid_window(mapping_case):
    c=build(mapping_case,pause_after=1)
    with pytest.raises(ValueError,match='priority_staged_window_not_authorized'):
        _unit(c.ledger,c.manifest,c.case.store.run_id)


def test_v2_rejects_new_tools_and_v3_rejects_old_global_repair(mapping_case):
    c=build(mapping_case,pause_after=11);state=c.case.store.load()
    for version,phase,tool in [('relation-reasoning-v2','relation_repair','revise_relation_content'),
                                (contract.VERSION,'relation_repair','repair_relations')]:
        candidate=copy.deepcopy(state);candidate['manifest']['relation_reasoning']=version;candidate['phase']=phase
        assert relation_reasoning.gate(Action(tool,{},'Explicit proposal.',[]),candidate)[0] is False


def test_two_clause_qualification_freezes_after_six_calls(case,mapping_case,monkeypatch):
    from scripts.relation_reasoning_preflight import TwoClauseSlice
    from ada.state import priority_admission as admission, priority_delivery_runtime as runtime
    from ada.state.priority_delivery_budget import QUALIFICATION
    source=TwoClauseSlice(case.source.original)
    for key in ('rules','conditions','catalog'):setattr(source,key,getattr(case.source.original,key))
    case.source=source;case.manifest.pop('gate_a_delivery')
    c=build(mapping_case,max_proposals=6)
    assert c.result['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED',c.result
    assert len(c.transport.calls)==6 and c.ledger.usage()[0]==6
    admission.bind(c.ledger,c.case.store.run_id,source=source,store=c.case.store,model=c.model,knowledge=c.case.knowledge)
    # Temporary fixture ledger has no paid priority grant. Only enumerate its
    # single test run to exercise the candidate exporter; _unit remains denied.
    monkeypatch.setattr(runtime,'records',lambda ledger:[{'unit':QUALIFICATION,'run_id':c.case.store.run_id}])
    packet=admission.qualification_packet(c.ledger)
    assert packet['candidate']['requirements']==c.case.store.load()['requirements']
    assert packet['candidate']['relation_lineage']['relation_staging']['formal_acceptance'] is False
    assert admission.qualification_packet(c.ledger,read_only=True)==packet
    assert run(source,c.model,c.case.tools,c.case.store,c.manifest)==c.result
    assert c.ledger.usage()[0]==6


@pytest.mark.parametrize('failure',[None,'counter_rollback','approval_changed','sandbox','artifact_tamper'])
def test_staged_full_route_preserves_downstream_failures(tmp_path,failure):
    from docs.audits.gate_a_staging_full_route import probe
    if failure=='counter_rollback':
        with pytest.raises(ValueError,match='delivery_checkpoint_tool_calls_changed'):
            probe(tmp_path/'route',failure=failure)
        return
    receipt=probe(tmp_path/'route',failure=failure)
    assert receipt['api_calls']==0 and receipt['real_business_acceptance'] is False
    assert receipt['fake_transport_calls']==22 and receipt['owner_responses']==1
    if failure is None:assert receipt['external_data_checks']['passed']
    else:assert receipt['stop_reason'] not in {'COMPLETE','REQUIREMENT_ACCEPTANCE_COMPLETE'}


def test_revoked_method_permission_stops_before_mapping_request(mapping_case):
    c=build(mapping_case,pause_after=11)
    grants=c.case.root/'knowledge'/'grants.json'
    saved=json.loads(grants.read_bytes())
    for item in saved['documents'].values():item['cloud_roles']=[]
    grants.write_text(json.dumps(saved))
    with pytest.raises(PermissionError):run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)
    assert len(c.transport.calls)==11 and c.ledger.usage()[0]==11
