"""Schema expresses host contracts from normal context, not evaluation answers."""
import copy
import pytest
from ada.adapters.relation_reasoning import schema
from ada.domain import relation_reasoning as c
from ada.adapters.readiness_schema import validate_native_schema


def envelope(phase='relation_draft',clause='TASK-A'):
    return {'specification':{'clauses':[{'id':'TASK-A','text':'A normal task.'},{'id':'TASK-B','text':'Another task.'}],
        'confirmed_business_reference':{'facts':[{'id':'POLICY-X','text':'A normal rule.'}]}},
        'state':{'phase':phase,'current_clause':{'id':clause},'validation_scope':{'deep_clause_ids':['TASK-A']},
        'requirements_sha256':'a'*64,'plan_sha256':'b'*64,'critique_sha256':'c'*64,
        'relation_plan':{'operations':[{'id':'OP-X'}],'relations':[{'id':'LINK-Y'}]},
        'relation_critique':{'findings':[{'id':'ISSUE-X'}]}}}


def params(e):
    s=schema(e)['json_schema']['schema'];validate_native_schema(s)
    return s['properties']['parameters']['properties']


def test_draft_current_clause_and_coverage_from_normal_input():
    p=params(envelope());r=p['requirements']['items']['properties']
    assert r['specification_refs']['items']=={'enum':['TASK-A']}
    assert r['specification_refs']['maxItems']==r['specification_refs']['minItems']==1
    assert r['coverage']=={'enum':['deep']}
    r=params(envelope(clause='TASK-B'))['requirements']['items']['properties']
    assert r['specification_refs']['items']=={'enum':['TASK-B']} and r['coverage']=={'enum':['not_evaluated']}
    with pytest.raises(ValueError,match='relation_enum'):c.shape('manufacturing-spec-v1',r['specification_refs']['items'])


def test_hashes_and_existing_ids_are_bound_without_shared_schema_mutation():
    before=copy.deepcopy(c.PLAN);e=envelope();p=params(e)
    assert p['mappings']['items']['properties']['item_id']=={'enum':['OP-X','LINK-Y']}
    plan=params(envelope('relation_plan'))['plan']
    assert plan['properties']['operations']['items']['properties']['basis']['properties']['clause_id']=={'enum':['TASK-A','TASK-B','POLICY-X']}
    assert c.PLAN==before
    e=envelope('relation_repair');p=params(e)
    for key in ('requirements_sha256','plan_sha256','critique_sha256'):assert p[key]=={'enum':[e['state'][key]]}
    assert p['updates']['items']['properties']['specification_refs']['items']=={'enum':['TASK-A','TASK-B']}
    assert p['dispositions']['minItems']==p['dispositions']['maxItems']==1
    assert p['dispositions']['items']['properties']['issue_id']=={'enum':['ISSUE-X']}
    e['state']['relation_critique']['findings']=[]
    assert params(e)['dispositions']['maxItems']==0
    assert c.PLAN==before


def test_case_scopes_do_not_leak_between_requests():
    e=envelope('relation_plan');p=params(e)
    e['specification']['clauses']=[{'id':'OTHER','text':'Independent scope.'}]
    e['specification']['confirmed_business_reference']['facts']=[]
    second=params(e)['plan']['properties']['operations']['items']['properties']['basis']['properties']['clause_id']
    assert second=={'enum':['OTHER']}
    first=p['plan']['properties']['operations']['items']['properties']['basis']['properties']['clause_id']
    assert first=={'enum':['TASK-A','TASK-B','POLICY-X']}


@pytest.mark.parametrize('present',[False,True])
def test_absent_or_null_normal_rules_match_host_optional_contract(present):
    e=envelope('relation_plan')
    if present:e['specification']['confirmed_business_reference']=None
    else:e['specification'].pop('confirmed_business_reference')
    p=params(e)['plan']['properties']['operations']['items']['properties']['basis']['properties']['clause_id']
    assert p=={'enum':['TASK-A','TASK-B']}
