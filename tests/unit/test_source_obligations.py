"""Neutral bookkeeping and semantic non-guarantees; no evaluator answers."""
import copy
from types import SimpleNamespace
import pytest
from jsonschema import Draft202012Validator
from ada.adapters.catalog import digest
from ada.adapters.relation_reasoning import schema
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.thin_contract import _relax
from ada.adapters.relation_reference_checks import diagnose_references
from ada.domain import source_obligations as c, relation_staging as staged
from ada.domain.contracts import Action
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_reasoning as workflow
from tests.unit.test_relation_contract_v2 import spec, req, state, plan


def setup():
    s=state();s['source_version']='neutral-v1';s['manifest']['plan']['max_proposals_per_run']=6
    s['manifest'].update(relation_reasoning=staged.VERSION,reference_policy=ANCHORED)
    s['manifest'][c.KEY]=c.POLICY
    p=plan();ids=list(c.c.sources(spec()))
    p['operations'][0]['basis']['source_ids']=ids
    rows=[{'source_id':sid,'applicability':'applies','rationale':'该正常来源约束本项登记。',
        'available_facts':['正常文件中的已知约束'],'required_facts':['取得对应对象当前记录和适用条件'],
        'computed_outputs':['目标代理依据记录计算的结果'],'operation_ids':[p['operations'][0]['id']]} for sid in ids]
    return s,Action('plan_relations',{'plan':p,'source_obligations':rows},'Plan source facts.',[])


def check_and_apply(s,a):
    e=workflow.context(SimpleNamespace(specification=spec()),s)
    public=schema(e)['json_schema']['schema']
    assert not list(Draft202012Validator(public).iter_errors(vars(a)))
    assert not diagnose(vars(a),_relax(public)).errors
    assert not diagnose_references(a,s,spec()).errors
    workflow.apply(s,a,spec());s['model_calls']+=1;s['tool_calls']+=1


def drafted():
    s,a=setup();check_and_apply(s,a)
    for i,clause in enumerate(('TASK-A','TASK-B')):
        a=Action('draft_related_requirements',{'requirements':[req(i,clause)],'mappings':[]},'Draft neutral facts.',[])
        check_and_apply(s,a)
    return s


def critique(s,verdict='covered'):
    rows=[{'source_id':sid,'verdict':verdict,'rationale':'按正常原文检查候选内容，不证明完整。',
        'requirement_targets':[{'requirement_id':'R0','field':'description','index':None}],
        'finding_ids':[]} for sid in c.c.sources(spec())]
    return Action('critique_relations',{'requirements_sha256':digest(s['requirements']),
        'critique':{'findings':[],'coverage_note':'Neutral software fixture only.'},'source_reviews':rows},'Review normal sources.',[])


def test_six_steps_bind_sources_preserve_critic_isolation_and_no_pass():
    s=drafted();e=workflow.context(SimpleNamespace(specification=spec()),s)
    assert 'source_obligation_plan' not in e['state'] and 'relation_plan' not in e['state']
    assert e['state']['normal_source_ids']==list(c.c.sources(spec()))
    a=critique(s);check_and_apply(s,a)
    e=workflow.context(SimpleNamespace(specification=spec()),s)
    assert e['state']['source_obligation_review']['formal_acceptance'] is False
    repair=Action('revise_relation_content',{'requirements_sha256':digest(s['requirements']),
        'plan_sha256':digest(s['relation_plan']),'critique_sha256':digest(s['relation_critique']),
        'plan_updates':{'operations':[],'relations':[]},'updates':[],'dispositions':[]},'Retain neutral content.',[])
    check_and_apply(s,repair)
    assert s['relation_staging']['source_review_receipts']['source_obligation_plan']==s['source_obligation_plan']
    targets=[[{'requirement_id':'R0','field':'description','index':None}] for _ in s['relation_staging']['slots']]
    check_and_apply(s,Action('select_relation_targets',{'staged_sha256':s['relation_staging']['sha256'],'selections':targets},'Select existing text.',[]))
    assert s['model_calls']==6
    assert s['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert not s.get('acceptance')


@pytest.mark.parametrize('defect',['missing','duplicate','unknown','wrong_operation','no_facts','missing_field'])
def test_planning_rejects_skipped_sources_without_mutation(defect):
    s,a=setup();p=a.parameters
    if defect=='missing':p['source_obligations'].pop()
    elif defect=='duplicate':p['source_obligations'][1]=copy.deepcopy(p['source_obligations'][0])
    elif defect=='unknown':p['source_obligations'][0]['source_id']='ABSENT'
    elif defect=='wrong_operation':p['source_obligations'][0]['operation_ids']=['ABSENT']
    elif defect=='no_facts':
        for k in ('available_facts','required_facts','computed_outputs'):p['source_obligations'][0][k]=[]
    else:p.pop('source_obligations')
    before=copy.deepcopy(s)
    assert diagnose_references(a,s,spec()).errors
    with pytest.raises(ValueError):workflow.apply(s,a,spec())
    assert s==before


@pytest.mark.parametrize('verdict',['gap','uncertain'])
def test_missing_conditions_need_explicit_finding_and_normal_basis(verdict):
    s=drafted();a=critique(s);row=a.parameters['source_reviews'][0];row['verdict']=verdict
    with pytest.raises(ValueError,match='normal_source_finding_required'):workflow.apply(s,a,spec())
    row['finding_ids']=['FIND-A']
    a.parameters['critique']['findings']=[{'id':'FIND-A','kind':'uncertain',
        'basis':{'source_ids':[row['source_id']]},'requirement_anchors':['R0'],'requirement_targets':[],
        'missing_or_unsupported':'记录是预计状态还是完成状态尚未明确。',
        'admissible_situation':'两种解释均可能，需正常业务依据。','affected_scope':'TASK-A'}]
    check_and_apply(s,a)
    assert s['source_obligation_review']['rows'][0]['verdict']==verdict
    assert not s['source_obligation_review']['formal_acceptance']


def test_not_applicable_and_unknown_are_explicit_not_guessed():
    s,a=setup();r=a.parameters['source_obligations'][0]
    r.update(applicability='not_applicable',operation_ids=[],required_facts=[],available_facts=[],computed_outputs=[])
    check_and_apply(s,a)
    assert s['source_obligation_plan']['rows'][0]['applicability']=='not_applicable'
    # This structural check does not prove the model's not-applicable judgment.
    assert not s['source_obligation_plan']['formal_acceptance']


@pytest.mark.parametrize('content',['误译后的不同含义','预计状态被写成完成状态','把计算结果误写为必要输入'])
def test_semantic_errors_remain_model_judgments_not_hardcoded_detection(content):
    s,a=setup();a.parameters['source_obligations'][0]['required_facts']=[content]
    check_and_apply(s,a)
    assert s['source_obligation_plan']['rows'][0]['required_facts']==[content]
    assert not s['source_obligation_plan']['formal_acceptance']


def test_existing_paid_window_cannot_enable_new_offline_policy():
    from types import SimpleNamespace
    from ada.state.priority_delivery_runtime import _unit
    with pytest.raises(ValueError,match='paid_window_not_authorized'):
        _unit(SimpleNamespace(plan={}),{c.KEY:c.POLICY})


def test_legacy_v3_does_not_accept_or_require_new_rows():
    s,a=setup();s['manifest'].pop(c.KEY);a.parameters.pop('source_obligations')
    check_and_apply(s,a)
    assert 'source_obligation_plan' not in s
    e=workflow.context(SimpleNamespace(specification=spec()),s)
    assert c.KEY not in e['state']


@pytest.mark.parametrize('value',[None,'unknown',False,{},[]])
def test_invalid_explicit_policy_rejected_at_manifest_boundary(value):
    s,_=setup();s['manifest'][c.KEY]=value
    with pytest.raises(ValueError,match='normal_source_review_policy_invalid'):
        workflow.validate(s['manifest'])


def test_missing_policy_preserves_legacy_and_enabled_policy_requires_v3():
    assert c.validate_policy({}) is False
    assert c.validate_policy({c.KEY:c.POLICY,'relation_reasoning':staged.VERSION}) is True
    with pytest.raises(ValueError,match='normal_source_review_policy_invalid'):
        c.validate_policy({c.KEY:c.POLICY,'relation_reasoning':'relation-reasoning-v2'})
