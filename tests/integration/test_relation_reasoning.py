"""Real graph and projection with fake transport; never semantic acceptance."""
import copy
import json
import socket

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.relation_reasoning import project, pack_repeated_text, unpack_repeated_text
from ada.agent.readiness import context, run
from ada.domain.contracts import Action
from ada.domain import relation_reasoning as contract
from ada.policies.readiness import check
from ada.state import relation_reasoning as workflow
from ada.state.readiness_store import ReadinessStore
from ada.state import delivery_comparison_budget
from ada.tools.readiness import ReadinessTools
from scripts.relation_reasoning_preflight import probe


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', lambda *a, **k: (_ for _ in ()).throw(AssertionError('network forbidden')))


@pytest.fixture
def small(tmp_path):
    result, state, model = probe(tmp_path)
    assert result['mechanism_complete'] and result['admitted']
    return tmp_path, result, state, model


def repair_parameters(state):
    return {'requirements_sha256': digest(state['requirements']), 'plan_sha256': digest(state['relation_plan']),
            'critique_sha256': digest(state['relation_critique']), 'plan_updates': {'operations': [], 'relations': []},
            'updates': [], 'mappings': [{k:v for k,v in m.items()} for m in state['relation_mapping_receipt']['mappings']],
            'dispositions': []}


def repair_state(state):
    s=copy.deepcopy(state);s['phase']='relation_repair';s['done']=False
    p=repair_parameters(s)
    for m in p['mappings']:
        for t in m['targets']: t.pop('requirement_version',None)
    return s,p


def test_exact_five_steps_and_critic_isolation(small):
    _, result, state, model=small
    assert [m['phase'] for m in model.calls]==['relation_plan','relation_draft','relation_draft','relation_critique','relation_repair']
    assert state['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert not state.get('acceptance')
    critic=json.loads(model.payloads[3]['messages'][1]['content'])['context']
    assert critic['state']['requirements']==state['relation_initial_draft']
    assert not {'relation_plan','analysis_items','analysis_resolution','condition_reviews'} & critic['state'].keys()
    assert critic['observations']==[] and critic['state']['known_evidence']==[]
    assert critic['specification']['method_reference_design_convention']
    assert result['api_calls']==0 and result['semantic_quality']=='NOT_TESTED'


def test_entire_missing_requirement_can_be_added_without_false_quote(small):
    _,_,state,model=small;s,p=repair_state(state)
    basis=copy.deepcopy(s['relation_plan']['operations'][0]['basis'])
    issue={'id':'MISS','kind':'missing_requirement','basis':basis,'requirement_quotes':[],
           'missing_or_unsupported':'Synthetic missing input','admissible_situation':'Neutral missing condition','affected_scope':'S1'}
    s['relation_critique']={'findings':[issue],'coverage_note':'Synthetic test'}
    contract.validate_critique(s['relation_critique'],s['requirements'],model.spec)
    new={k:v for k,v in s['requirements'][0].items() if k!='version'};new['id']='NEW'
    p.update(critique_sha256=digest(s['relation_critique']),updates=[new],dispositions=[{'issue_id':'MISS','decision':'accept',
        'basis':basis,'rationale':'Add input condition based on normal clause','affected_requirement_ids':['NEW']}])
    old=copy.deepcopy(s['requirements']); workflow.apply(s,Action('repair_relations',p,'Test',[]),model.spec)
    assert s['requirements'][:-1]==old and s['requirements'][-1]['id']=='NEW'
    assert not s.get('acceptance')


@pytest.mark.parametrize('fault',['stale','fake_close','bad_quote','duplicate_id','missing_disposition','dangling_dependency'])
def test_invalid_repair_is_atomic(small,fault):
    _,_,state,model=small;s,p=repair_state(state)
    basis=copy.deepcopy(s['relation_plan']['operations'][0]['basis'])
    issue={'id':'I','kind':'uncertain','basis':basis,'requirement_quotes':[],
        'missing_or_unsupported':'Unknown fixture condition','admissible_situation':'Unknown fixture situation','affected_scope':'S1'}
    s['relation_critique']={'findings':[issue],'coverage_note':'Test'}
    p['critique_sha256']=digest(s['relation_critique'])
    p['dispositions']=[{'issue_id':'I','decision':'unresolved','basis':basis,'rationale':'Unresolved','affected_requirement_ids':[]}]
    if fault=='stale':p['requirements_sha256']='a'*64
    elif fault=='fake_close':p['dispositions'][0].update(decision='accept',affected_requirement_ids=[s['requirements'][0]['id']])
    elif fault=='bad_quote':p['mappings'][0]['targets'][0]['quote']='NOT IN ANY DEFINITION'
    elif fault=='duplicate_id':
        v={k:v for k,v in s['requirements'][0].items() if k!='version'};p['updates']=[v,v]
    elif fault=='missing_disposition':p['dispositions']=[]
    else:
        v={k:v for k,v in s['requirements'][0].items() if k!='version'};v['dependencies']=['NONEXISTENT'];p['updates']=[v]
    before=copy.deepcopy(s)
    with pytest.raises(ValueError):workflow.apply(s,Action('repair_relations',p,'Test',[]),model.spec)
    assert s==before


def test_changed_fields_revalidate_all_retained_mappings(small):
    _,_,state,model=small;s,p=repair_state(state)
    target=p['mappings'][0]['targets'][0]
    v=next({k:v for k,v in r.items() if k!='version'} for r in s['requirements'] if r['id']==target['requirement_id'])
    v[target['field']]=['Entirely different field text']
    p['updates']=[v]
    with pytest.raises(ValueError,match='relation_target_quote_missing'):
        workflow.apply(s,Action('repair_relations',p,'Test',[]),model.spec)


def test_unresolved_is_not_data_blocked_and_approvals_invalidated(small):
    _,_,state,model=small;s,p=repair_state(state)
    for k in ('approval','plan','acceptance','acceptance_plan','artifact','before'):s[k]={'old':True}
    workflow.apply(s,Action('repair_relations',p,'Test',[]),model.spec)
    assert all(k not in s for k in ('approval','plan','acceptance','acceptance_plan','artifact','before'))
    assert s['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'


def test_no_relation_tool_or_paid_mode_leaks_to_old_window(small):
    _,_,state,_=small
    legacy=copy.deepcopy(state);legacy['manifest'].pop('relation_reasoning')
    assert check(Action('plan_relations',{},'Test',[]),legacy)==(False,'relation_mode_required')
    with pytest.raises(ValueError,match='comparison_relation_mode_not_authorized'):
        delivery_comparison_budget.run_model(None,state['manifest'])
    for tool in ('search_knowledge','inspect_source','prepare_view','accept_requirements'):
        assert not check(Action(tool,{},'Test',[]),state)[0]


def test_projection_rejects_hidden_critic_plan_and_oversized_input(small):
    _,_,_,model=small
    critic=json.loads(model.payloads[3]['messages'][1]['content'])['context']
    bad=copy.deepcopy(critic);bad['state']['relation_plan']={'secret_plan':'must not be supplied'}
    with pytest.raises(ModelCallError,match='relation_projection_fields'):project(model.config,bad)
    bad=copy.deepcopy(critic);bad['specification']['oversized']='x'*200000
    with pytest.raises(ModelCallError,match='input_projection_too_large'):project(model.config,bad)


def test_text_packing_exact_roundtrip_with_nulls_and_escaped_paths():
    value={'a/b':{'~key':'long '*60},'x':['long '*60,None,{'extra':'long '*60}], 'other':'different '*50}
    assert unpack_repeated_text(pack_repeated_text(value))==value
    assert len(canonical(pack_repeated_text(value)))<len(canonical(value))


def test_truncation_retains_usage_and_is_incomplete(small,monkeypatch):
    _,_,_,model=small
    monkeypatch.setattr(model,'post',lambda *a:{'model':model.config.model_id,'usage':{'prompt_tokens':10,'completion_tokens':12},
        'choices':[{'message':{'content':'{}'},'finish_reason':'length'}]})
    raw,usage=model.model.propose_projected(model.payloads[0])
    assert usage['error']=='incomplete_or_unsupported_finish' and usage['output_tokens']==12


def test_completed_checkpoint_cannot_repeat_calls(small):
    root,_,state,model=small
    from scripts.relation_reasoning_preflight import TwoClauseSlice,CatalogSource
    source=TwoClauseSlice(CatalogSource(root/'environment'))
    run_id=next((root/'runs').iterdir()).name
    before=len(model.calls)
    store=ReadinessStore(root/'runs',resume=run_id)
    try:
        run(source,model,ReadinessTools(source,None,knowledge=model.model.knowledge),store,state['manifest'],offline_owner=True)
    finally:store.close()
    assert len(model.calls)==before


def test_each_step_survives_real_checkpoint_reopen(tmp_path):
    result,state,model=probe(tmp_path,checkpoint_each=True)
    assert result['mechanism_complete'] and len(model.calls)==5
    assert state['model_calls']==5


def test_revoked_method_blocks_projection_before_transport(small):
    root,_,_,model=small
    gpath=root/'knowledge/grants.json'; g=json.loads(gpath.read_bytes())
    for doc in g['documents'].values(): doc['cloud_roles']=[]
    gpath.write_bytes(canonical(g))
    envelope=json.loads(model.payloads[3]['messages'][1]['content'])['context']
    with pytest.raises(ModelCallError,match='knowledge_projection_revoked_or_changed'):
        model.model.project(envelope)


def test_native_schema_and_host_contract_reject_extra_or_blank_values():
    with pytest.raises(ValueError):contract.shape({'id':'A','extra':'x'},contract.obj(id=contract.IDENT))
    with pytest.raises(ValueError):contract.shape(' ',contract.txt())
    with pytest.raises(ValueError):contract.shape('A',{'type':'string','not':{}})


@pytest.mark.parametrize('clauses',[
    [{'id':'S1','text':'Compare requested book copies with copies available in the library.'},
     {'id':'S2','text':'If copies are borrowed, use their expected return times; unknown returns remain unknown.'}],
    [{'id':'S1','text':'Compare laboratory bookings with available device capacity for the same interval.'},
     {'id':'S2','text':'Maintenance blocks use until its recorded completion; conflicting records require clarification.'}],
])
def test_contract_transfers_to_nonmanufacturing_normal_specs(clauses):
    from scripts.relation_reasoning_preflight import fixture_plan,requirements,mappings
    from ada.domain.readiness import DataRequirement
    spec={'clauses':clauses}
    plan=fixture_plan(spec)
    contract.validate_plan(plan,spec)
    reqs=[DataRequirement.parse(r,{'S1','S2'}).record() for r in requirements(spec,4)]
    receipt=contract.validate_mappings(mappings(plan,reqs),plan,reqs,complete=True)
    assert receipt['formal_acceptance'] is False
