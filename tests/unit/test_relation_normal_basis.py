"""Normal authority citations only; no manufacturing answers or model outputs."""
import copy
import pytest
from ada.adapters.catalog import digest
from ada.domain.relation_reasoning import basis_valid,validate_plan
from scripts.relation_reasoning_preflight import fixture_plan


def spec():
    rules={'classification':'synthetic_business_rule','version':'test-v1','facts':[
        {'id':'POLICY-1','text':'Only the declared observation period is relevant.'}]}
    return {'clauses':[{'id':'S1','text':'Review the supplied observation.'},
        {'id':'S2','text':'Record unresolved questions.'}], 'confirmed_business_reference':rules,
        'business_reference_provenance':{'source':'case:rules','source_sha256':digest(rules)}}


def test_normal_rule_basis_valid_without_replacing_clause_coverage():
    s=spec();p=fixture_plan(s);op=copy.deepcopy(p['operations'][0]);op['id']='OP-POLICY'
    op['basis']={'clause_id':'POLICY-1','quote':'declared observation period'};p['operations'].append(op)
    validate_plan(p,s)
    p['operations']=[op]
    with pytest.raises(ValueError,match='clause_coverage'):validate_plan(p,s)


def test_missing_fabricated_or_wrong_quote_cannot_pass():
    s=spec()
    for value in ({'clause_id':'MISSING','quote':'declared observation period'},
        {'clause_id':'POLICY-1','quote':'fabricated requirement'},
        {'clause_id':'S1','quote':'declared observation period'}):
        with pytest.raises(ValueError,match='basis_missing'):basis_valid(value,s)


@pytest.mark.parametrize('change',['classification','hash','duplicate','collision'])
def test_unverified_or_ambiguous_rule_authority_rejected(change):
    s=spec();r=s['confirmed_business_reference']
    if change=='classification':r['classification']='model_proposal'
    if change=='hash':s['business_reference_provenance']['source_sha256']='0'*64
    if change=='duplicate':r['facts'].append(copy.deepcopy(r['facts'][0]))
    if change=='collision':r['facts'][0]['id']='S1'
    if change!='hash':s['business_reference_provenance']['source_sha256']=digest(r)
    with pytest.raises(ValueError,match='business_basis_'):
        basis_valid({'clause_id':'S1','quote':'Review'},s)


def test_method_document_does_not_become_normal_business_authority():
    s=spec();s['method_reference_design_convention']={'id':'METHOD-1','text':'A possible method.'}
    with pytest.raises(ValueError,match='basis_missing'):
        basis_valid({'clause_id':'METHOD-1','quote':'A possible method.'},s)
