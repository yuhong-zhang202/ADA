"""Host registration and actual-file acceptance, with explicit test review authority."""
from copy import deepcopy

import pytest

from ada.adapters.catalog import digest
from ada.domain.acceptance_plan import (TrustedReview, acceptance_conditions,
    build_acceptance_candidate, freeze_acceptance_plan, verify_acceptance_plan)
from ada.domain.readiness import DataRequirement
from ada.reporting.readiness import report
from ada.tools.readiness import ReadinessTools
from tests.integration.test_gate_a_route import requirements as scripted_requirements
from tests.unit.test_gate_a import source, view, evidence, parameters


@pytest.fixture
def candidate(source):
    refs={item['id'] for item in source.specification['clauses']}
    requirements=[DataRequirement.parse(item,refs).record() for item in scripted_requirements()]
    tools=ReadinessTools(source,None)
    plan=tools.plan(parameters(source),requirements,evidence(source))
    mappings=[{'condition_id':item['condition_id'],
               'check_ids':[check['id'] for check in source.conditions['checks']],
               'basis_refs':['S1','RULE-ID'],
               'reason':'Explicit structural test fixture; not a real semantic review.'}
              for item in acceptance_conditions(requirements)]
    body=build_acceptance_candidate(source,requirements,plan,mappings)
    trusted=TrustedReview('test-review-task','a'*64,digest(body),'test-registry-event')
    frozen=freeze_acceptance_plan(source,requirements,plan,body,trusted)
    return tools,requirements,plan,body,frozen


def test_full_exact_condition_inventory_and_real_before_after(source,candidate,tmp_path):
    tools,requirements,plan,body,frozen=candidate
    assert {item['field'] for item in body['conditions']}=={
        'description','information','relationships','freshness','source_conditions','acceptance','alternative'}
    for item in body['conditions']:
        assert item['text_sha256']==digest(item['exact_text'])
        assert item['check_definitions_sha256']
    kwargs=dict(acceptance_plan=frozen,requirements=requirements,execution_plan=plan)
    before=tools.accept(**kwargs)
    assert before['formal_outcome']=='INCOMPLETE' and before['artifact_sha256'] is None
    after=tools.accept(view(source,tmp_path/'view.tsv'),**kwargs)
    assert after['formal_outcome']=='PASS'
    assert all(item['formal_outcome']=='PASS' for item in after['condition_results'])
    state={'requirements':requirements,'before':before,'acceptance':after,'plan':plan,
           'acceptance_plan':frozen,'artifact':{'view_path':str(tmp_path/'view.tsv')},
           'source_version':source.version,'model_calls':0,'tool_calls':0,'evidence':[]}
    result=report(state,'test')
    assert result['requirements'][0]['outcome']=='FIXED' and result['deep_scope_ready']
    assert not result['whole_target_ready']
    assert result['requirements'][1]['outcome'] is None


def test_plain_dict_selfclaimed_review_cannot_freeze(source,candidate):
    _,requirements,plan,body,frozen=candidate
    with pytest.raises(ValueError,match='trusted_review_required'):
        freeze_acceptance_plan(source,requirements,plan,body,frozen['review'])
    wrong=TrustedReview('real-task','a'*64,'b'*64,'event')
    with pytest.raises(ValueError,match='review_candidate_mismatch'):
        freeze_acceptance_plan(source,requirements,plan,body,wrong)


@pytest.mark.parametrize('attack',['omit','duplicate','unknown_check','unknown_basis','text','reason','check_definition'])
def test_missing_or_modified_coverage_cannot_freeze(source,candidate,attack):
    _,requirements,plan,body,_=candidate
    changed=deepcopy(body)
    entry=changed['conditions'][0]
    if attack=='omit': changed['conditions'].pop()
    elif attack=='duplicate': changed['conditions'][-1]=entry
    elif attack=='unknown_check': entry['check_ids']=['invented-check']
    elif attack=='unknown_basis': entry['basis_refs']=['invented-rule']
    elif attack=='text': entry['exact_text']='different meaning'
    elif attack=='reason': entry['reason']=''
    else: entry['check_definitions_sha256'][entry['check_ids'][0]]='a'*64
    trusted=TrustedReview('test','a'*64,digest(changed),'event')
    with pytest.raises(ValueError,match='acceptance_'):
        freeze_acceptance_plan(source,requirements,plan,changed,trusted)


@pytest.mark.parametrize('attack',['requirements','plan','validator','review','specification'])
def test_changed_bound_version_invalidates_before_data_read(source,candidate,attack):
    _,requirements,plan,_,frozen=candidate
    if attack=='requirements':
        requirements[0]['description']='changed'
    elif attack=='plan':
        plan['bindings']['R1'].pop()
    elif attack=='validator':
        frozen['candidate']['validator_hashes']['tools/validation/readiness.py']='a'*64
    elif attack=='review':
        frozen['review']['report_sha256']='b'*64
    else:
        source.specification['title']='changed in memory'
    with pytest.raises(ValueError,match='acceptance_'):
        verify_acceptance_plan(source,requirements,plan,frozen)


def test_unsupported_condition_stays_unverified_despite_green_checks(source,candidate,tmp_path):
    tools,requirements,plan,body,_=candidate
    mappings=[{key:item[key] for key in ('condition_id','check_ids','basis_refs','reason')}
              for item in body['conditions']]
    mappings[0]['check_ids']=[]
    mappings[0]['reason']='No executable check supports this condition.'
    changed=build_acceptance_candidate(source,requirements,plan,mappings)
    frozen=freeze_acceptance_plan(source,requirements,plan,changed,
        TrustedReview('test','a'*64,digest(changed),'event'))
    after=tools.accept(view(source,tmp_path/'view.tsv'),acceptance_plan=frozen,
        requirements=requirements,execution_plan=plan)
    assert after['passed'] and after['formal_outcome']=='INCOMPLETE'
    assert after['condition_results'][0]['formal_outcome'] is None
    assert after['requirement_results'][0]['semantic_coverage']=='UNSUPPORTED'


def test_actual_artifact_corruption_never_gets_review_override(source,candidate,tmp_path):
    tools,requirements,plan,_,frozen=candidate
    path=view(source,tmp_path/'view.tsv')
    path.write_text(path.read_text().replace('MATCHED','UNMATCHED',1))
    after=tools.accept(path,acceptance_plan=frozen,requirements=requirements,execution_plan=plan)
    assert not after['passed'] and after['formal_outcome']=='INCOMPLETE'
    assert after['requirement_results'][0]['formal_outcome']=='NOT_SATISFIED'


@pytest.mark.parametrize('attack',['missing','plan','requirements','source','conditions','artifact'])
def test_stale_before_result_cannot_support_formal_fixed(source,candidate,tmp_path,attack):
    tools,requirements,plan,_,frozen=candidate
    kwargs=dict(acceptance_plan=frozen,requirements=requirements,execution_plan=plan)
    before=tools.accept(**kwargs)
    after=tools.accept(view(source,tmp_path/'view.tsv'),**kwargs)
    if attack=='missing': before={}
    else:
        key={'plan':'acceptance_plan_id','requirements':'requirements_sha256',
             'source':'source_version','conditions':'conditions_version','artifact':'artifact_sha256'}[attack]
        before[key]='changed'
    state={'requirements':requirements,'before':before,'acceptance':after,'plan':plan,
           'acceptance_plan':frozen,'artifact':{'view_path':str(tmp_path/'view.tsv')},
           'source_version':source.version,'model_calls':0,'tool_calls':0,'evidence':[]}
    result=report(state,'test')
    assert result['requirements'][0]['outcome']=='INCOMPLETE' and not result['deep_scope_ready']


def test_legacy_green_checks_do_not_gain_formal_acceptance(source,candidate,tmp_path):
    tools,_,_,_,_=candidate
    result=tools.accept(view(source,tmp_path/'view.tsv'))
    assert result['passed'] and 'formal_outcome' not in result
