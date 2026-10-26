"""Neutral complete contracts; no source rows, model transport or evaluator data."""
import copy

import pytest

from ada.adapters.catalog import canonical,digest
from ada.adapters.relation_reference_checks import diagnose_references,diagnose_repair_references
from ada.domain import relation_contract_v2 as c
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement
from ada.domain.reference_policy import ANCHORED,LEGACY
from scripts.priority_interface_preflight import build,_seed_plan,_seed_requirement,_seed_critique


def fixture(family,*,anchored=True):
    case=build('priority-interface-'+family);state=copy.deepcopy(case.host_state);spec=case.source.specification
    if anchored:state['manifest']['reference_policy']=ANCHORED
    if family=='plan':parameters={'plan':_seed_plan()}
    elif family=='draft':parameters={'requirements':[_seed_requirement()], 'mappings':[
        {'item_id':'OP-A','targets':[{'requirement_id':'REQ-A','field':'information','index':0}]}]}
    elif family=='critique':
        critique=_seed_critique()
        if anchored:
            for item in critique['findings']:item['requirement_anchors']=[]
        parameters={'requirements_sha256':digest(state['requirements']),'critique':critique}
    else:
        if anchored:
            for item in state['relation_critique']['findings']:item['requirement_anchors']=[]
            state['relation_critique_receipt']=c.validate_critique(state['relation_critique'],state['requirements'],spec,reference_policy=ANCHORED)
        parameters={'requirements_sha256':digest(state['requirements']),'plan_sha256':digest(state['relation_plan']),
            'critique_sha256':digest(state['relation_critique']),'plan_updates':{'operations':[],'relations':[]},
            'updates':[],'mappings':[{'item_id':'OP-A','targets':[{'requirement_id':'REQ-A','field':'information','index':0}]}],
            'dispositions':[{'issue_id':'ISSUE-A','decision':'unresolved','basis':{'source_ids':['TASK-A']},
                'rationale':'Retain neutral uncertainty.','affected_requirement_ids':['REQ-A']}]}
    return Action(tool=c.PHASE_TO_TOOL[state['phase']],parameters=parameters,reason='Check the public software contract.'),state,spec


def errors(action,state,spec):return diagnose_references(action,state,spec)


@pytest.mark.parametrize('family',['plan','draft','critique','repair'])
def test_valid_four_stage_contracts_and_diagnostics_are_pure(family):
    action,state,spec=fixture(family);before=canonical([vars(action),state,spec])
    report=errors(action,state,spec)
    assert not report.errors and not report.skipped_checks and not report.truncated
    assert canonical([vars(action),state,spec])==before


@pytest.mark.parametrize('family',['plan','draft','critique','repair'])
def test_legacy_dispatch_retains_old_behavior(family):
    action,state,spec=fixture(family,anchored=False)
    old=diagnose_repair_references(action.parameters,state,spec) if family=='repair' else None
    result=errors(action,state,spec)
    assert result==old if old is not None else not result.errors
    state['manifest']['reference_policy']=LEGACY
    assert errors(action,state,spec)==result


@pytest.mark.parametrize('bad_state',[None,[],{'manifest':None}])
def test_legacy_malformed_context_keeps_terminal_diagnostic(bad_state):
    action,_,spec=fixture('repair',anchored=False)
    report=diagnose_repair_references(action.parameters,bad_state,spec)
    assert report.total_errors==1 and report.errors[0].code=='reference_context_not_safe'
    assert report.errors[0].target is None


def test_plan_source_clause_and_same_response_operation_domains_are_complete():
    action,state,spec=fixture('plan');plan=action.parameters['plan']
    other=copy.deepcopy(plan['operations'][0]);other['id']='OP-B';plan['operations'].append(other)
    plan['operations'][0]['basis']['source_ids']=['unknown-source']
    plan['operations'][0]['clause_refs']=['unknown-clause']
    plan['relations']=[{'id':'LINK-A','basis':{'source_ids':['TASK-A']},'kind':'comparison',
        'description':'Neutral comparison.','operation_ids':['unknown-operation'],'operands':['Input'],
        'object_unit_scope':'Object scope','time_perspective':'Current snapshot','trigger_alternatives_unknowns':'Unknown'}]
    report=errors(action,state,spec)
    targets={e.path:e.target.values for e in report.errors if e.target}
    assert targets[('parameters','plan','operations',0,'basis','source_ids',0)]==('TASK-A','RULE-A','RULE-B')
    assert targets[('parameters','plan','operations',0,'clause_refs',0)]==('TASK-A',)
    assert targets[('parameters','plan','relations',0,'operation_ids',0)]==('OP-A','OP-B')
    assert all(e.target for e in report.errors)


def test_plan_coverage_and_duplicates_are_located_but_not_locally_repaired():
    action,state,spec=fixture('plan');spec=copy.deepcopy(spec)
    spec['clauses'].append({'id':'TASK-B','text':'A second neutral task.'})
    report=errors(action,state,spec)
    assert any(e.code=='plan_clause_coverage_missing' and e.path==('parameters','plan','operations') and e.target is None for e in report.errors)
    action.parameters['plan']['operations'].append(copy.deepcopy(action.parameters['plan']['operations'][0]))
    assert any(e.code=='plan_identity_duplicate' for e in errors(action,state,spec).errors)


def test_draft_same_batch_dependency_mapping_and_index_domains():
    action,state,spec=fixture('draft');other=_seed_requirement();other['id']='REQ-B'
    action.parameters['requirements'].append(other)
    action.parameters['requirements'][0]['dependencies']=['REQ-A']
    action.parameters['mappings'][0]['item_id']='unknown-item'
    action.parameters['mappings'][0]['targets'][0]['index']=19
    report=errors(action,state,spec);targets={e.path:e.target.values for e in report.errors if e.target}
    assert targets[('parameters','requirements',0,'dependencies',0)]==('REQ-B',)
    assert targets[('parameters','mappings',0,'item_id')]==('OP-A',)
    assert targets[('parameters','mappings',0,'targets',0,'index')]==(0,1)
    assert all(e.target for e in report.errors)


@pytest.mark.parametrize('mode',['empty','unknown_field','unknown_requirement'])
def test_critic_empty_or_dependent_domain_stops_without_guessing(mode):
    action,state,spec=fixture('critique');body={k:v for k,v in state['requirements'][0].items() if k!='version'}
    body['relationships']=[];state['requirements']=[DataRequirement.parse(body,{'TASK-A'}).record()]
    action.parameters['requirements_sha256']=digest(state['requirements'])
    target=action.parameters['critique']['findings'][0]['requirement_targets'][0]
    target.update(field='relationships',index=0)
    if mode=='unknown_field':target['field']='not_a_field'
    elif mode=='unknown_requirement':target['requirement_id']='unknown'
    report=errors(action,state,spec)
    assert any(e.target is None for e in report.errors)
    assert all(e.code!='remaining_host_contract_failure' for e in report.errors)
    assert not action.parameters['critique']['findings'][0]['requirement_anchors']


def test_critic_anchor_and_scalar_or_list_index_errors_have_exact_positions():
    action,state,spec=fixture('critique');issue=action.parameters['critique']['findings'][0]
    issue['requirement_anchors']=['unknown'];issue['requirement_targets'][0]['index']=0
    report=errors(action,state,spec);targets={e.path:e.target.values for e in report.errors if e.target}
    prefix=('parameters','critique','findings',0)
    assert targets[prefix+('requirement_anchors',0)]==('REQ-A',)
    assert targets[prefix+('requirement_targets',0,'index')]==(None,)
    assert all(e.target for e in report.errors)


@pytest.mark.parametrize('mode',['missing_relation','unsupported','duplicate_anchor','combined_limit','stale'])
def test_critic_global_conditions_remain_terminal(mode):
    action,state,spec=fixture('critique');issue=action.parameters['critique']['findings'][0]
    if mode=='missing_relation':issue.update(kind='missing_relation',requirement_targets=[])
    elif mode=='unsupported':issue.update(kind='unsupported_condition',requirement_targets=[],requirement_anchors=['REQ-A'])
    elif mode=='duplicate_anchor':issue['requirement_anchors']=['REQ-A','REQ-A']
    elif mode=='combined_limit':issue['requirement_anchors']=['REQ-A'];issue['requirement_targets']*=8
    else:action.parameters['requirements_sha256']='0'*64
    report=errors(action,state,spec)
    assert report.errors and any(e.target is None for e in report.errors)


def test_repeated_content_targets_and_dependencies_keep_existing_host_semantics():
    action,state,spec=fixture('critique');issue=action.parameters['critique']['findings'][0]
    issue['requirement_anchors']=['REQ-A'];issue['requirement_targets']*=7
    assert not errors(action,state,spec).errors
    action,state,spec=fixture('draft');other=_seed_requirement();other['id']='REQ-B'
    action.parameters['requirements'].append(other);action.parameters['requirements'][0]['dependencies']=['REQ-B','REQ-B']
    assert not errors(action,state,spec).errors


def test_repair_revalidates_new_critique_receipt_and_reports_disposition_basis():
    action,state,spec=fixture('repair')
    action.parameters['dispositions'][0]['basis']['source_ids']=['unknown']
    report=errors(action,state,spec)
    assert report.total_errors==1
    assert report.errors[0].path==('parameters','dispositions',0,'basis','source_ids',0)
    assert report.errors[0].target.values==('TASK-A','RULE-A','RULE-B')
    state['relation_critique_receipt']['requirements_sha256']='0'*64
    report=errors(action,state,spec)
    assert report.errors[0].code=='reference_context_not_safe' and report.errors[0].target is None


def test_repair_new_definition_invalidates_old_pointer_without_relocating_it():
    action,state,spec=fixture('repair');body=_seed_requirement();body['relationships']=[]
    action.parameters['updates']=[body]
    action.parameters['mappings'][0]['targets'][0].update(field='relationships',index=0)
    report=errors(action,state,spec)
    assert any(e.code=='reference_domain_empty' and e.path==('parameters','mappings',0,'targets',0,'index') for e in report.errors)
    assert action.parameters['mappings'][0]['targets'][0]['field']=='relationships'


def test_changed_normal_source_provenance_rejects_before_deriving_domains():
    action,state,spec=fixture('plan');spec=copy.deepcopy(spec)
    rules={'classification':'synthetic_business_rule','version':'r1','facts':[{'id':'rule','text':'Normal rule.'}]}
    spec.update(confirmed_business_reference=rules,business_reference_provenance={'source_sha256':'0'*64})
    report=errors(action,state,spec)
    assert report.errors[0].code=='reference_context_not_safe' and report.errors[0].target is None


@pytest.mark.parametrize('family',['plan','draft','repair'])
def test_ambiguous_identities_stop_before_constructing_any_reference_menu(family):
    action,state,spec=fixture(family)
    if family=='plan':action.parameters['plan']['operations']*=2
    elif family=='draft':
        action.parameters['requirements']*=2
        action.parameters['mappings'][0]['targets'][0]['requirement_id']='unknown'
    else:
        op=copy.deepcopy(state['relation_plan']['operations'][0])
        action.parameters['plan_updates']['operations']=[op,copy.deepcopy(op)]
    report=errors(action,state,spec)
    assert report.errors and all(e.target is None for e in report.errors)


def test_anchor_correction_uses_existing_leaf_mask_and_rechecks_whole_candidate():
    from ada.adapters.contract_repair import CLAIM_KEY,claim_once,prepare_plan,validate_replacement,ContractRepairError
    action,state,spec=fixture('critique');issue=action.parameters['critique']['findings'][0]
    issue.update(kind='missing_relation',requirement_targets=[],requirement_anchors=['unknown'])
    report=errors(action,state,spec)
    candidate=vars(action);raw=canonical(candidate).decode()
    plan=prepare_plan(run_id='software',parent_request_id='software:ada:0',parent_status='SETTLED',
        parent_raw=raw,snapshot_sha256=digest(state),report=report)
    claim=claim_once({},plan)[CLAIM_KEY]
    corrected=copy.deepcopy(candidate);corrected['parameters']['critique']['findings'][0]['requirement_anchors']=['REQ-A']
    assert validate_replacement(plan,canonical(corrected).decode(),claim=claim,current_snapshot_sha256=digest(state),
        full_validate=lambda value:diagnose_references(Action.parse(value),state,spec))==corrected
    corrected['parameters']['critique']['findings'][0]['kind']='uncertain'
    with pytest.raises(ContractRepairError):
        validate_replacement(plan,canonical(corrected).decode(),claim=claim,current_snapshot_sha256=digest(state),
            full_validate=lambda value:diagnose_references(Action.parse(value),state,spec))
