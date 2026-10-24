"""Neutral, zero-network probes of existing reference expressiveness, not new code."""
import json
import socket
from pathlib import Path
from ada.domain.readiness import DataRequirement
from ada.domain.requirement_trace import resolve_pointer_analysis
from ada.domain.relation_contract_v2 import bind_target, validate_mappings
from tests.unit.test_relation_contract_v2 import req, spec, plan


def main():
    socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(AssertionError('network forbidden'))
    body=req();body['information']=[f'Neutral information {i}' for i in range(20)]
    r=DataRequirement.parse(body,['TASK-A','TASK-B']).record()
    assert len(body)==14 and len(r)==15 and 'version' not in body
    item={'id':'A1','clause_id':'TASK-A','kind':'necessary_inputs','text':'Neutral inputs'}
    target={'requirement_id':'R0','field':'information','index':None}
    def resolve(targets):
        return resolve_pointer_analysis([item],[r],spec(),
            [{'analysis_id':'A1','targets':targets}],[],reference_mode='field_pointer_v2')
    rows=[]
    result=resolve([target])
    assert result['resolutions'][0]['targets'][0]['quote']==body['information']
    assert result['semantic_acceptance'] is False
    rows.append({'case':'O_whole_20_item_list','result':'accepted_exact_list_not_semantic_pass'})
    targets=[dict(target,index=i) for i in range(20)]
    for label,call in [('O_expanded_20_targets',lambda:resolve(targets)),
                       ('N_whole_list_null',lambda:bind_target(target,[r])),
                       ('N_expanded_20_targets',lambda:validate_mappings(
                           [{'item_id':'OP1','targets':targets}],plan(),[r],complete=False))]:
        try:call()
        except ValueError as exc:rows.append({'case':label,'result':'rejected','error':str(exc)})
        else:raise AssertionError(label+' unexpectedly accepted')
    assert bind_target(dict(target,index=19),[r])['quote']==body['information'][19]
    rows.append({'case':'N_last_element_19','result':'accepted_exact_element_not_semantic_pass'})
    result={'base_commit':'f98017c4f449c0690c409c98ef5f8394f63bc120','api_calls':0,
            'runtime_changed':False,'model_requirement_fields':14,'stored_fields_with_host_version':15,
            'cases':rows,'conclusion':'Keep existing reference semantics and disclose package difference; no lossless forced expansion.'}
    out=Path('docs/reports/gate_a_interface_reference_probe.json')
    with out.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
