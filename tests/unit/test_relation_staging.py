"""Neutral contract tests for observed ID mixing and the approved split behavior."""
import copy
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import CLAIM_KEY, ContractRepairError, claim_once, prepare_plan, validate_replacement
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.relation_reference_checks import diagnose_references
from ada.adapters.relation_staging import schema
from ada.domain import relation_staging as c, relation_contract_v2 as v2
from ada.domain.contracts import Action
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_staging as workflow
from tests.unit.test_relation_reference_checks import fixture, add_objects


@pytest.fixture
def staged(fixture):
    p,state,spec=copy.deepcopy(fixture)
    state['manifest'].update(relation_reasoning=c.VERSION,reference_policy=ANCHORED)
    state.update(source_version='neutral-source',method_reference={'body':'Neutral method.'},model_calls=4,tool_calls=4)
    for f in state['relation_critique']['findings']:f['requirement_anchors']=[]
    p['critique_sha256']=digest(state['relation_critique'])
    state['relation_critique_receipt']=v2.validate_critique(state['relation_critique'],state['requirements'],spec,reference_policy=ANCHORED)
    add_objects(p)
    maps=p.pop('mappings')
    action=Action('revise_relation_content',p,'Explicit neutral content revision.',[])
    before=copy.deepcopy(state)
    workflow.apply(state,action,spec)
    targets={row['item_id']:row['targets'] for row in maps}
    selection=Action('select_relation_targets',{'staged_sha256':state['relation_staging']['sha256'],
        'selections':[targets[slot] for slot in state['relation_staging']['slots']]},'Select exact existing content.',[])
    return before,action,state,selection,spec


def test_new_ids_and_plan_links_freeze_before_selection(staged):
    before,content,state,selection,spec=staged
    assert state['requirements']==before['requirements']
    assert state['relation_plan']==before['relation_plan']
    assert state['relation_staging']['slots']==['OP-A','OP-B','OP-C','LINK-C']
    assert state['relation_staging']['requirements'][-1]['id']=='REQ-C'
    original=copy.deepcopy(state)
    workflow.apply(state,selection,spec)
    assert state['requirements']==original['relation_staging']['requirements']
    assert state['relation_dispositions'][0]['decision']=='unresolved'
    assert state['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert not state.get('acceptance')
    _,mappings,receipt=c.bind_selections(original,selection.parameters,spec)
    assert mappings==state['relation_mappings'] and receipt==state['relation_mapping_receipt']


@pytest.mark.parametrize('defect',['dependency','clause','duplicate_id','source','disposition','accept_no_change'])
def test_content_contract_diagnostics_and_admission_agree(staged,defect):
    before,action,_,_,spec=staged;p=action.parameters
    if defect=='dependency':p['updates'][0]['dependencies']=['ABSENT']
    elif defect=='clause':p['plan_updates']['operations'][0]['clause_refs']=['ABSENT']
    elif defect=='duplicate_id':p['updates']*=2
    elif defect=='source':p['dispositions'][0]['basis']['source_ids']=['ABSENT']
    elif defect=='disposition':p['dispositions']=[]
    else:p['dispositions'][0]['decision']='accept'
    report=diagnose_references(action,before,spec)
    assert report.errors
    with pytest.raises(ValueError):workflow.apply(before,action,spec)
    assert not before.get('relation_staging')


def test_local_content_correction_preserves_all_other_fields(staged):
    before,action,_,_,spec=staged
    corrected=copy.deepcopy(vars(action));action.parameters['dispositions'][0]['basis']['source_ids']=['ABSENT']
    report=diagnose_references(action,before,spec)
    plan=prepare_plan(run_id='neutral',parent_request_id='neutral:4',parent_status='SETTLED',
        parent_raw=canonical(vars(action)).decode(),snapshot_sha256=digest(before),report=report)
    def validate(value):return diagnose_references(value,before,spec)
    claim=claim_once({},plan)[CLAIM_KEY]
    assert validate_replacement(plan,canonical(corrected).decode(),claim=claim,
        current_snapshot_sha256=digest(before),full_validate=validate)==corrected
    corrected['parameters']['updates'][0]['description']+=' Extra semantic rewrite.'
    with pytest.raises(ContractRepairError,match='frozen_content'):
        validate_replacement(plan,canonical(corrected).decode(),claim=claim,
            current_snapshot_sha256=digest(before),full_validate=validate)


def test_dynamic_schema_matches_standard_and_host_domains(staged):
    _,_,state,action,spec=staged
    from jsonschema import Draft202012Validator
    envelope=workflow.context(SimpleNamespace(specification=spec),state)
    public=schema(envelope)['json_schema']['schema'];validator=Draft202012Validator(public)
    assert not list(validator.iter_errors(vars(action)))
    assert not diagnose(vars(action),public).errors
    assert not diagnose_references(action,state,spec).errors
    # Swapping legal selections is not proof of semantic equivalence.
    action.parameters['selections'][0],action.parameters['selections'][2]=action.parameters['selections'][2],action.parameters['selections'][0]
    assert not list(validator.iter_errors(vars(action)))
    assert not diagnose_references(action,state,spec).errors
    _,maps,_=c.bind_selections(state,action.parameters,spec)
    assert maps[0]['item_id']=='OP-A' and maps[0]['targets'][0]['requirement_id']=='REQ-C'


def test_slot_out_of_range_is_terminal_not_a_hidden_semantic_attempt(staged):
    _,_,state,action,spec=staged
    public=schema(workflow.context(SimpleNamespace(specification=spec),state))['json_schema']['schema']
    action.parameters['selections'][0][0]['index']=19
    report=diagnose(vars(action),public,host_validate=lambda value:diagnose_references(value,state,spec))
    assert report.errors and all(e.target is None for e in report.errors)
    with pytest.raises(ContractRepairError):
        prepare_plan(run_id='neutral',parent_request_id='neutral:5',parent_status='SETTLED',
            parent_raw=canonical(vars(action)).decode(),snapshot_sha256=digest(state),report=report)


@pytest.mark.parametrize('field',['description','information','dependencies'])
def test_frozen_target_domains_do_not_infer_empty_list_content(staged,field):
    _,_,state,action,spec=staged
    target=action.parameters['selections'][0][0]
    target.update(field=field,index=None if field=='description' else 0)
    report=diagnose_references(action,state,spec)
    if field=='dependencies':assert report.errors
    else:assert not report.errors
