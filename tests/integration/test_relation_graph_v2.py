"""Actual graph v2 with offline transport; no semantic or provider claims."""
import copy,json,socket
import pytest
from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.relation_reasoning import unpack_repeated_text
from ada.domain import relation_contract_v2 as c
from ada.domain.contracts import Action
from ada.state import relation_reasoning as workflow
from scripts.relation_reasoning_preflight import probe
from tests.unit.test_relation_budget import amended,manifest
from ada.state import relation_budget as budget


@pytest.fixture(autouse=True)
def network_forbidden(monkeypatch):
    monkeypatch.setattr(socket.socket,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('network forbidden')))


@pytest.fixture
def small(tmp_path):
    result,state,model=probe(tmp_path,approved_capacity=True,contract_version=c.VERSION,checkpoint_each=True)
    assert result['admitted'] and result['mechanism_complete']
    return result,state,model


def repair(state):
    s=copy.deepcopy(state);s.update(phase='relation_repair',done=False)
    p={'requirements_sha256':digest(s['requirements']),'plan_sha256':digest(s['relation_plan']),
       'critique_sha256':digest(s['relation_critique']),'plan_updates':{'operations':[],'relations':[]},'updates':[],
       'mappings':[{'item_id':m['item_id'],'targets':[{k:t[k] for k in ('requirement_id','field','index')} for t in m['targets']]}
                   for m in s['relation_mapping_receipt']['mappings']],'dispositions':[]}
    return s,p


def test_graph_all_five_steps_receipts_and_critic_isolation(small):
    result,s,m=small
    assert len(m.calls)==5 and not s.get('acceptance')
    critic=unpack_repeated_text(json.loads(m.payloads[3]['messages'][1]['content']))
    assert not {'relation_plan','relation_basis_receipt','relation_mappings','relation_versions'}&critic['state'].keys()
    assert critic['state']['requirements']==s['relation_initial_draft']
    assert s['relation_basis_receipt']['formal_acceptance'] is False
    assert all(t['origin']=='host_selected_field_binding' for x in s['relation_mapping_receipt']['mappings'] for t in x['targets'])
    assert all('source_ids' in x['basis'] and 'quote' not in x['basis'] for x in s['relation_plan']['operations'])


@pytest.mark.parametrize('fault',['stale','scope','bad_index','unknown_target','incomplete_mapping','fake_close'])
def test_revision_checks_are_atomic_and_not_weakened(small,fault):
    _,state,m=small;s,p=repair(state)
    if fault=='stale':p['requirements_sha256']='0'*64
    elif fault=='scope':
        r={k:v for k,v in s['requirements'][0].items() if k!='version'};r['specification_refs']=['S2'];p['updates']=[r]
    elif fault=='bad_index':p['mappings'][0]['targets'][0]['index']=19
    elif fault=='unknown_target':p['mappings'][0]['targets'][0]['requirement_id']='UNKNOWN'
    elif fault=='incomplete_mapping':p['mappings'].pop()
    else:
        issue={'id':'I','kind':'uncertain','basis':{'source_ids':['S1']},'requirement_targets':[],
            'missing_or_unsupported':'Neutral uncertainty','admissible_situation':'Neutral case','affected_scope':'S1'}
        s['relation_critique']={'findings':[issue],'coverage_note':'Neutral fixture'};p['critique_sha256']=digest(s['relation_critique'])
        p['dispositions']=[{'issue_id':'I','decision':'accept','basis':{'source_ids':['S1']},'rationale':'Claims a change',
                           'affected_requirement_ids':[s['requirements'][0]['id']]}]
    before=copy.deepcopy(s)
    with pytest.raises(ValueError):workflow.apply(s,Action('repair_relations',p,'Test',[]),m.spec)
    assert s==before


def test_explicit_repair_pointer_binds_new_version_not_old_receipt(small):
    _,s,m=small;s,p=repair(s);old=copy.deepcopy(s['relation_mapping_receipt']);t=p['mappings'][0]['targets'][0]
    r=copy.deepcopy(next({k:v for k,v in r.items() if k!='version'} for r in s['requirements'] if r['id']==t['requirement_id']))
    r[t['field']][t['index']]='Changed explicitly selected final input';p['updates']=[r]
    workflow.apply(s,Action('repair_relations',p,'Test',[]),m.spec)
    new=s['relation_mapping_receipt']['mappings'][0]['targets'][0]
    assert new['quote']=='Changed explicitly selected final input'
    assert new['requirement_version']!=old['mappings'][0]['targets'][0]['requirement_version']
    assert s['relation_versions'][-1]['mapping_receipt']==old
    assert not s.get('acceptance') and not s['relation_mapping_receipt']['formal_acceptance']


def test_permissions_checked_before_v2_projection(small,monkeypatch):
    _,_,m=small;e=unpack_repeated_text(json.loads(m.payloads[0]['messages'][1]['content']))
    def denied(*a):raise ModelCallError('permission_revoked')
    monkeypatch.setattr(m.model,'_check_knowledge',denied)
    with pytest.raises(ModelCallError,match='permission_revoked'):m.model.project(e)


def test_current_paid_window_does_not_authorize_v2(tmp_path):
    l=amended(tmp_path);v=manifest(l,budget.CAL);v['relation_reasoning']=c.VERSION
    with pytest.raises(ValueError,match='relation_run_config_not_authorized'):l.register_run(budget.CAL,v)
    assert l.usage()==budget.BASELINE;l.close()


def test_whole_missing_requirement_and_new_plan_item_are_addable(small):
    _,s,m=small;s,p=repair(s);before=copy.deepcopy(s['requirements'])
    issue={'id':'MISS','kind':'missing_requirement','basis':{'source_ids':['S1']},'requirement_targets':[],
        'missing_or_unsupported':'Neutral missing input','admissible_situation':'Neutral admissible case','affected_scope':'S1'}
    s['relation_critique']={'findings':[issue],'coverage_note':'Neutral test'}
    p['critique_sha256']=digest(s['relation_critique'])
    new=copy.deepcopy({k:v for k,v in s['requirements'][0].items() if k!='version'});new['id']='ADDED'
    operation=copy.deepcopy(s['relation_plan']['operations'][0]);operation['id']='ADDED_OP'
    p['updates']=[new];p['plan_updates']['operations']=[operation]
    p['mappings'].append({'item_id':'ADDED_OP','targets':[{'requirement_id':'ADDED','field':'information','index':0}]})
    p['dispositions']=[{'issue_id':'MISS','decision':'accept','basis':{'source_ids':['S1']},
        'rationale':'New neutral definition supplied','affected_requirement_ids':['ADDED']}]
    s['approval']={'obsolete':True};s['acceptance']={'obsolete':True}
    workflow.apply(s,Action('repair_relations',p,'Test',[]),m.spec)
    assert s['requirements'][:-1]==before and s['requirements'][-1]['id']=='ADDED'
    assert not s.get('approval') and not s.get('acceptance')
    assert s['relation_versions'][-1]['requirements']==before
    assert s['relation_dispositions'][0]['decision']=='accept' and not s['relation_mapping_receipt']['formal_acceptance']
