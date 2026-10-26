"""Offline full raw-wire capacity; neutral candidates, no ledger or provider."""
import argparse
import copy
import functools
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import prepare_plan, build_repair_payload, ContractRepairError
from ada.adapters.mapping_representation import wire_diagnostics
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.adapters.thin_contract import interpret, expand_action
from ada.agent.readiness import validate_correction_candidate
from ada.domain.action_audit import SEPARATED
from ada.domain.mapping_representation import GROUPED, normalize
from ada.domain.relation_contract_v2 import TARGET
from scripts import audit_text_capacity_preflight as audit

FAMILIES=(('maximum_plan',32,64,1),('interleaved_two_targets',16,32,2),
          ('interleaved_eight_targets',8,4,8))


def adapter(cap,knowledge=None):
    model=ReadinessModel(audit.offline_config(cap),None)
    model.interface_version='thin-contract-v1'
    model.bind_audit_policy(SEPARATED);model.bind_mapping_policy(GROUPED)
    if knowledge is not None:model.bind_knowledge(knowledge)
    return model


def interleaved_action(action,envelope,target_count):
    """Synthetic edge selections for pressure only; never transforms live output."""
    result=copy.deepcopy(action)
    if result['tool'] not in {'draft_related_requirements','repair_relations'} or target_count==1:
        return result
    requirements={r['id']:r for r in envelope['state']['requirements']}
    for r in result['parameters'].get('requirements',[])+result['parameters'].get('updates',[]):
        requirements[r['id']]=r
    groups=[]
    for row in result['parameters']['mappings']:
        first=copy.deepcopy(row['targets'][0]);requirement=requirements[first['requirement_id']]
        selected=[first]
        fields=[first['field']]+[f for f in TARGET['properties']['field']['enum'] if f!=first['field']]
        for field in fields:
            value=requirement[field]
            for index in (range(len(value)) if isinstance(value,list) else (None,)):
                candidate={'requirement_id':requirement['id'],'field':field,'index':index}
                if candidate not in selected:selected.append(candidate)
                if len(selected)==target_count:break
            if len(selected)==target_count:break
        if len(selected)!=target_count:raise ValueError('neutral_target_capacity_unavailable')
        groups.append({'item_id':row['item_id'],'targets':selected})
    result['parameters']['mappings']=[{'item_id':g['item_id'],'targets':[g['targets'][i]]}
        for i in range(target_count) for g in groups]
    if len(result['parameters']['mappings'])>96:raise ValueError('neutral_raw_row_limit')
    return result


def invalid_candidate(corrected,tool):
    if tool not in {'draft_related_requirements','repair_relations'}:
        return audit.invalid_reference(corrected)
    value=copy.deepcopy(corrected);rows=value['parameters']['mappings']
    # Pick a later interleaved information target when available; this produces
    # an actual canonical/raw coordinate difference without an ambiguous item ID.
    choices=[(i,j) for i,r in enumerate(rows) for j,t in enumerate(r['targets'])
             if t['field']=='information' and t['index']==1]
    i,j=choices[0] if choices else (0,0)
    target=rows[i]['targets'][j]
    target['index']=[target['index']] if tool=='draft_related_requirements' else 19
    return value,('parameters','mappings',i,'targets',j,'index')


def correction_rows(envelope,knowledge,name,cap,action,host_state,*,target_count=1):
    action=interleaved_action(action,envelope,target_count)
    host_state=copy.deepcopy(host_state);host_state['manifest']['mapping_policy']=GROUPED
    _,_,parent,binding=audit.measure(envelope,knowledge,name,cap)
    valid=audit.wire_action(action,binding);schema=json.loads(binding.schema_json);rid=binding.request_id
    def full_validate(wire):
        host,receipt=interpret(canonical(wire).decode(),binding,envelope,request_id=rid,
            audit_policy=SEPARATED,mapping_policy=GROUPED)
        return wire_diagnostics(validate_correction_candidate(json.loads(host),host_state,
                                envelope['specification']),receipt)
    base=diagnose(valid,schema,host_validate=full_validate)
    if base.errors or base.skipped_checks:
        raise ValueError(('mapping_pressure_fixture_not_host_valid',name,base.feedback_json))
    rows=[]
    for variant,reason in audit.REASONS.items():
        model=adapter(cap,knowledge);model.bind_thin_request(rid)
        corrected=copy.deepcopy(valid);corrected['reason']=reason
        candidate,path=invalid_candidate(corrected,action['tool']);raw=canonical(candidate).decode()
        report=diagnose(candidate,schema,host_validate=full_validate)
        try:
            original_action=expand_action(raw,binding,envelope,request_id=rid,
                audit_policy=SEPARATED,mapping_policy=GROUPED)
            normalized,receipt=normalize(original_action,GROUPED)
            canonical_size=len(canonical(audit.wire_action(normalized,binding)))
            canonical_rows=len(normalized['parameters'].get('mappings',[]));normalization_error=None
        except ValueError as exc:
            receipt=None;canonical_size=None;canonical_rows=None;normalization_error=str(exc)
        row={'case':name,'variant':variant,'mapping_policy':GROUPED,
            'reason_characters':len(reason),'raw_characters':len(raw),'raw_utf8_bytes':len(raw.encode()),
            'raw_mapping_rows':len(candidate['parameters'].get('mappings',[])),
            'canonical_mapping_rows':canonical_rows,'canonical_candidate_bytes':canonical_size,
            'original_candidate_bytes':len(canonical(candidate)),'parent_normalization_error':normalization_error,
            'input_measured_from_original_wire':True,'invalid_reference_path':list(path),
            'diagnostic_error_codes':[e.code for e in report.errors],
            'diagnostic_paths':[list(e.path) for e in report.errors],
            'mapping_receipt_sha256':digest(receipt),'parent_payload_sha256':digest(parent),
            'candidate_sha256':digest(candidate),'feedback_bytes':len(report.feedback_json.encode()),
            'whole_candidate_retained':True,'whole_parent_payload_retained':True,'api_calls':0}
        try:
            plan=prepare_plan(run_id='offline-mapping-capacity',parent_request_id=rid,
                parent_status='SETTLED',parent_raw=raw,snapshot_sha256=digest(envelope),report=report)
        except ContractRepairError as exc:
            row.update(status='REPAIR_NOT_ELIGIBLE',error=str(exc),admitted=False)
            rows.append(row);continue
        payload=build_repair_payload(parent,plan)
        assert payload['messages'][:-1]==parent['messages']
        assert json.loads(payload['messages'][-1]['content'])['original_candidate']==candidate
        accounted=object.__new__(StageAccountedModel);accounted.model=model
        rebuilt,child=accounted._repair_binding(parent,binding,envelope,plan,rid+':contract:1')
        assert canonical(rebuilt)==canonical(payload)
        model.config=audit.offline_config(190000);model.bind_thin_request(child.request_id)
        with patch.object(model,'_thin_projection',lambda e,r:(copy.deepcopy(payload),child)):
            try:
                assert canonical(model.project(envelope))==canonical(payload);error=None
            except ModelCallError as exc:error=exc.category
        measured=audit.sizes(payload)
        margin=measured['wire_bytes']*10<=262144*9 and measured['conservative_input_tokens']*10<=190000*9
        checked=diagnose(corrected,schema,host_validate=full_validate)
        assert not checked.errors and not checked.skipped_checks
        corrected_host,corrected_receipt=interpret(canonical(corrected).decode(),binding,envelope,
            request_id=rid,audit_policy=SEPARATED,mapping_policy=GROUPED)
        row.update(status='COMPLETE_ORIGINAL_WIRE_CORRECTION_MEASURED',**measured,input_cap=190000,
            wire_cap=262144,ten_percent_margin=margin,runtime_error=error,
            admitted=margin and error is None and len(raw)<=65536,
            corrected_full_host_valid=True,corrected_mapping_receipt_sha256=digest(corrected_receipt),
            corrected_host_sha256=digest(json.loads(corrected_host)),
            corrected_raw_characters=len(canonical(corrected).decode()),
            corrected_raw_utf8_bytes=len(canonical(corrected)),
            response_character_limit_passed=len(raw)<=65536,
            contract_repair_plan_sha256=plan.plan_sha256)
        rows.append(row)
    return rows


def boundary_report():
    def row(item,index=0,count=1):
        return {'item_id':item,'targets':[{'requirement_id':'R-'+str(index+i),
            'field':'information','index':0} for i in range(count)]}
    cases=[('96_raw_rows',[row('OP-'+str(i)) for i in range(96)],True),
        ('97_raw_rows',[row('OP-'+str(i)) for i in range(97)],False),
        ('one_row_eight_targets',[row('OP-A',count=8)],True),
        ('one_row_nine_targets',[row('OP-A',count=9)],False),
        ('eight_split_targets',[row('OP-A',i) for i in range(8)],True),
        ('nine_split_targets',[row('OP-A',i) for i in range(9)],False),
        ('duplicate_across_rows',[row('OP-A'),row('OP-A')],False)]
    results=[]
    for name,rows,expected in cases:
        action={'tool':'repair_relations','parameters':{'mappings':rows},
            'reason':'Neutral shape boundary, not a valid business candidate.','evidence_ids':[]}
        try:normalize(action,GROUPED);accepted=True;error=None
        except ValueError as exc:accepted=False;error=str(exc)
        results.append({'case':name,'expected_shape_acceptance':expected,'actual_shape_acceptance':accepted,
            'error':error,'passed':accepted==expected,'semantic_acceptance':False})
    return results


def run_report(normal_freeze):
    reports=[];original_plan=audit.neutral.fixture_plan
    for name,operations,relations,targets in FAMILIES:
        fixture_plan=lambda spec,*a,**k:original_plan(spec,operations,relations)
        with patch.object(audit,'adapter',adapter), patch.object(audit,'correction_rows',
            functools.partial(correction_rows,target_count=targets)), patch.object(audit.neutral,'fixture_plan',fixture_plan):
            result=audit.pressure_report(normal_freeze)
        result.update(family=name,neutral_plan_operations=operations,neutral_plan_relations=relations,
            neutral_mapping_targets_per_item=targets,mapping_policy=GROUPED,
            fixture_graph_only_not_runtime_plan=True)
        reports.append(result)
    boundaries=boundary_report()
    return {'version':'mapping-representation-capacity-v1','mapping_policy':GROUPED,
        'api_calls':0,'credentials_read':False,'original_ledger_read':False,'normal_inputs_read':True,
        'historical_candidates_or_rubric_read':False,'reports':reports,'shape_boundaries':boundaries,
        'all_reachable_payloads_fit':all(r['all_reachable_payloads_fit'] for r in reports),
        'all_budget_legal_incomplete_payloads_fit':all(r['all_budget_legal_incomplete_payloads_fit'] for r in reports),
        'all_boundaries_enforced':all(r['passed'] for r in boundaries),
        'all_measured_payloads_fit':all(r['all_ordinary_fit'] and r['all_measured_corrections_fit'] for r in reports),
        'limitations':['Finite neutral envelopes do not guarantee arbitrary model output capacity.',
            '24-query cases lack align/owner slots; 27-query and rejected-refinement continuations are extra stress, not complete reachable routes.',
            'Original wire, complete parent, candidate and feedback determine correction input size; canonical shrinkage is comparison data only.',
            'Original character, HTTP and output hard limits remain stops; no real provider output or semantic quality was tested.'],
        'semantic_acceptance':False,'paid_authorized':False}


def implementation_hashes():
    hashes=audit.implementation_hashes()
    test=Path('tests/unit/test_mapping_representation_capacity.py')
    hashes[str(test)]=hashlib.sha256(test.read_bytes()).hexdigest()
    return hashes


def admitted_report(result):
    return all(result[key] for key in ('all_reachable_payloads_fit',
        'all_budget_legal_incomplete_payloads_fit','all_boundaries_enforced'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--normal-freeze',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();before=implementation_hashes();result=run_report(args.normal_freeze)
    result['implementation_sha256']=implementation_hashes()
    result['implementation_unchanged_during_measurement']=before==result['implementation_sha256']
    result['implementation_sha256_at_start']=before
    with args.output.open('x') as out:json.dump(result,out,ensure_ascii=False,indent=2);out.write('\n')
    print(json.dumps({key:result[key] for key in ('all_reachable_payloads_fit',
        'all_budget_legal_incomplete_payloads_fit','all_boundaries_enforced','all_measured_payloads_fit','api_calls')}))
    return 0 if admitted_report(result) and result['implementation_unchanged_during_measurement'] else 2


if __name__=='__main__':raise SystemExit(main())
