"""Same declared neutral geometry and whole-wire corrections, plus frozen slots.

The older graph generates pressure inputs only. New state transitions and public
adapters project both new steps; graph integration is tested separately. No API,
credential, original ledger, rubric or actual model output is used here.
"""
import argparse
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ada.adapters.catalog import digest
from ada.domain.contracts import Action
from ada.domain import relation_staging as contract
from ada.state import relation_staging as workflow
from docs.audits import gate_a_reference_capacity as reference


def staged_input(envelope, profile):
    result=reference.envelope_for_policy(envelope,profile)
    if result['state'].get('relation_reasoning')=='relation-reasoning-v2':
        result['state']['relation_reasoning']=contract.VERSION
    return result


def mapping_step(envelope, action, host, profile, target_count):
    host=reference.host_for_policy(host,profile,envelope['specification'])
    host['manifest']['relation_reasoning']=contract.VERSION
    host['source_version']='neutral-capacity-source'
    host['method_reference']=copy.deepcopy(envelope['specification']['method_reference_design_convention'])
    revised=reference.action_for_policy(action,envelope,profile)
    # Preserve the inherited model-selected neutral targets and target counts.
    expanded=reference.mapping.interleaved_action(revised,envelope,target_count)
    from ada.domain.mapping_representation import normalize, GROUPED
    expanded,_=normalize(expanded,GROUPED)
    targets={row['item_id']:row['targets'] for row in expanded['parameters']['mappings']}
    revised['tool']='revise_relation_content';revised['parameters'].pop('mappings')
    after=copy.deepcopy(host)
    workflow.apply(after,Action(**revised),envelope['specification'])
    mapping_envelope=workflow.context(SimpleNamespace(specification=envelope['specification']),after)
    mapping_action={'tool':'select_relation_targets','reason':action['reason'],'evidence_ids':[],
        'parameters':{'staged_sha256':after['relation_staging']['sha256'],
                      'selections':[targets[slot] for slot in after['relation_staging']['slots']]}}
    return revised,host,mapping_envelope,mapping_action,after


def run_report(normal_freeze=None):
    inherited=reference.inherited;manifest=reference.read_manifest()
    reports=[];extra=[];extremes=[]
    original_plan=inherited.neutral.fixture_plan
    original_invalid=reference.mapping.invalid_candidate
    import testbed.manufacturing.prepare as generator
    original_save=generator.save
    def normal_save(path,value):
        if 'evaluation' not in Path(path).parts:return original_save(path,value)
    def invalid(candidate,tool):
        if tool=='select_relation_targets':
            value=copy.deepcopy(candidate)
            # Existing bounded unwrap correction, retaining the full original
            # response. An out-of-range frozen index is separately tested as
            # terminal: the public range is not a semantic repair menu.
            target=value['parameters']['selections'][0][0]
            target['index']=[target['index']]
            return value,('parameters','selections',0,0,'index')
        return original_invalid(candidate,tool)
    for family in manifest['inherited_geometry']['plan_families']:
        for profile in manifest['mandatory_routes']['anchor_profiles']:
            def measure(envelope,knowledge,name,cap):
                selected=staged_input(envelope,profile)
                row,model,payload,binding=reference.measure(selected,knowledge,name,cap,profile=profile)
                row['relation_reasoning']=contract.VERSION
                if name=='eight_clauses_40:22_queries_complete_route':
                    aligned=copy.deepcopy(selected);aligned['state']['requirements_review_required']=False
                    aligned['state']['calls_remaining']-=1
                    follow,*_=reference.measure(aligned,knowledge,name+':align_after_refinement',cap,profile=profile)
                    follow.update(scenario='reachable_suffix',plan_family=family['id'])
                    extra.append(follow)
                return row,model,payload,binding
            def corrections(envelope,knowledge,name,cap,action,host):
                selected=staged_input(envelope,profile)
                if selected['state'].get('relation_reasoning')==contract.VERSION:
                    host=copy.deepcopy(host);host['manifest']['relation_reasoning']=contract.VERSION
                    host['source_version']='neutral-capacity-source'
                    host['method_reference']=selected['specification']['method_reference_design_convention']
                jobs=[(selected,action,host,name,cap)]
                if action['tool']=='repair_relations':
                    revised,host,mapped,selection,after=mapping_step(selected,action,host,profile,family['mapping_targets_per_item'])
                    jobs=[(selected,revised,host,name,cap),(mapped,selection,after,name+':mapping',100000)]
                    row,*_=reference.measure(mapped,knowledge,name+':mapping',100000,profile=profile)
                    row.update(scenario='reachable_prefix',plan_family=family['id'],new_mapping_step=True)
                    extra.append(row)
                rows=[]
                for e,a,h,label,limit in jobs:
                    rows.extend(reference.correction_rows(e,knowledge,label,limit,a,h,profile=profile,
                        target_count=family['mapping_targets_per_item'],correction_cap=200000))
                return rows
            with patch.object(generator,'save',normal_save),patch.object(inherited,'adapter',reference.adapter), \
                 patch.object(inherited,'measure',measure),patch.object(inherited,'correction_rows',corrections), \
                 patch.object(reference.mapping,'invalid_candidate',invalid), \
                 patch.object(inherited.neutral,'fixture_plan',lambda spec,*a,**k:original_plan(spec,family['operations'],family['relations'])):
                report=inherited.pressure_report(normal_freeze)
            report.update(plan_family=family['id'],anchor_profile=profile['id'])
            reports.append(report)
            print(json.dumps({'measured_family':family['id'],'profile':profile['id']}),flush=True)
    # Retain the original syntax-extreme probes, add the new shared grammar.
    profile=manifest['mandatory_routes']['anchor_profiles'][1]
    def extreme_measure(envelope,knowledge,name,cap):
        selected=staged_input(envelope,profile)
        if name.startswith('eight_clauses_40:') and selected['state'].get('phase') in {'relation_critique','relation_repair'}:
            for shape in manifest['syntax_extremes']:
                changed=copy.deepcopy(selected)
                changed['state']['requirements']=reference.extreme_requirements(changed['state']['requirements'],shape['id'])
                changed['state']['requirements_sha256']=digest(changed['state']['requirements'])
                row,*_=reference.measure(changed,knowledge,shape['id']+':'+changed['state']['phase'],cap,profile=profile)
                row.update(scenario='syntax_extreme');extremes.append(row)
                if changed['state']['phase']=='relation_repair':
                    mapped=copy.deepcopy(changed);s=mapped['state']
                    s.pop('relation_critique');s.pop('critique_sha256')
                    s.update(phase='relation_mapping',staged_sha256='0'*64,
                        mapping_slots=[item['id'] for kind in ('operations','relations') for item in s['relation_plan'][kind]])
                    row,*_=reference.measure(mapped,knowledge,shape['id']+':relation_mapping',100000,profile=profile)
                    row.update(scenario='syntax_extreme');extremes.append(row)
        return reference.measure(selected,knowledge,name,cap,profile=profile)
    with patch.object(generator,'save',normal_save),patch.object(inherited,'adapter',reference.adapter), \
         patch.object(inherited,'measure',extreme_measure),patch.object(inherited,'correction_rows',lambda *a,**k:[]), \
         patch.object(inherited.neutral,'fixture_plan',lambda spec,*a,**k:original_plan(spec,32,64)):
        inherited.pressure_report(normal_freeze)
    rows=[r for report in reports for key in ('ordinary','corrections') for r in report[key]]+extra
    mandatory=[r for r in rows if r['scenario'].startswith('reachable')]
    stops=[r for r in mandatory if r.get('expected_contract_stop')]
    required=[r for r in mandatory if not r.get('expected_contract_stop')]
    passed=all(r['admitted'] for r in required)
    return {'version':'staged-capacity-v1','predeclared_manifest_sha256':reference.DECLARED_SHA256,
        'reports':reports,'additional_ordinary':extra,'syntax_extremes':extremes,
        'mandatory_route_capacity_status':'GO_OFFLINE_CAPACITY_ONLY' if passed else 'NO_GO',
        'required_payload_count':len(required),'expected_terminal_stops':len(stops),
        'mapping_input_cap':100000,'correction_input_cap':200000,
        'new_schedule':{'qualification_ordinary':[20000,100000,120000,100000,160000,100000],
                        'full_ordinary':[20000]+[120000]*8+[100000,160000,100000]+[160000]*26,
                        'owner_cap':4,'shared_correction_slots':1,'tool_cap':40},
        'semantic_acceptance':False,'paid_authorized':False,'model_api_calls':0,
        'normal_frozen_material_overlay_tested':normal_freeze is not None,
        'all_syntax_extremes_covered':all(r['admitted'] for r in extremes)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--normal-freeze',type=Path)
    args=parser.parse_args()
    before=reference.implementation_hashes()
    import socket
    with patch.object(socket.socket,'connect',reference.inherited.never_connect):
        result=run_report(args.normal_freeze)
    after=reference.implementation_hashes()
    result.update(implementation_sha256=after,implementation_unchanged=before==after)
    if before!=after:result['mandatory_route_capacity_status']='NO_GO_IMPLEMENTATION_CHANGED'
    with args.output.open('x') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps({k:result[k] for k in ('mandatory_route_capacity_status','required_payload_count','all_syntax_extremes_covered')}))
    return 0 if result['mandatory_route_capacity_status']=='GO_OFFLINE_CAPACITY_ONLY' else 2

if __name__=='__main__':raise SystemExit(main())
