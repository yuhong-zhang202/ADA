"""Extend every existing mandatory capacity route with neutral source bookkeeping.

No scoring keys, historical model answers, API or original-ledger writes.
The source rows are software pressure fixtures, not semantic quality evidence.
"""
import argparse
import copy
import json
from hashlib import sha256
import socket
from pathlib import Path
from unittest.mock import patch
from ada.adapters.catalog import digest
from ada.domain import source_obligations as source
from docs.audits import gate_a_staging_capacity as staged

TEXT = 'Neutral source obligation: preserve object identity, applicability and the distinction between a recorded fact and a computed result.'


def rows(tool, parameters, spec, requirements):
    result=[]
    for sid in source.c.sources(spec):
        if tool=='plan_relations':
            selected=[op['id'] for op in parameters['plan']['operations'] if sid in op['basis']['source_ids']]
            result.append({'source_id':sid,'applicability':'applies' if selected else 'uncertain',
                'rationale':TEXT,'available_facts':[TEXT+f' Available {i}.' for i in range(3)],
                'required_facts':[TEXT+f' Required {i}.' for i in range(3)],
                'computed_outputs':[TEXT+f' Computed {i}.' for i in range(3)],'operation_ids':selected})
        else:
            found=[f['id'] for f in parameters['critique']['findings'] if sid in f['basis']['source_ids']]
            result.append({'source_id':sid,'verdict':'gap' if found else 'covered','rationale':TEXT,
                'requirement_targets':[{'requirement_id':requirements[0]['id'],'field':'description','index':None}],
                'finding_ids':found})
    return result


def enrich(state,spec):
    """Capacity fixture state only; real Graph/replay is verified separately."""
    state['manifest'][source.KEY]=source.POLICY
    if 'relation_plan' in state:
        p={'plan':state['relation_plan']}
        state['source_obligation_plan']=source.bind_rows('plan_relations',rows('plan_relations',p,spec,[]),p,spec,[])
    if 'relation_critique' in state:
        p={'critique':state['relation_critique']}
        state['source_obligation_review']=source.bind_rows('critique_relations',rows('critique_relations',p,spec,state['requirements']),p,spec,state['requirements'])
    return state


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--normal-freeze',type=Path)
    args=parser.parse_args();reference=staged.reference
    before=reference.implementation_hashes()
    audit_hashes={str(p):sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),Path(staged.__file__))}
    old_input=staged.staged_input;old_action=reference.action_for_policy;old_host=reference.host_for_policy
    old_measure=reference.measure
    def context(envelope,profile):
        value=old_input(envelope,profile);s=value['state'];phase=s.get('phase')
        if phase not in {'relation_plan','relation_draft','relation_critique','relation_repair'}:return value
        s[source.KEY]=source.POLICY;s['normal_source_ids']=list(source.c.sources(value['specification']))
        temporary=enrich(dict(s,manifest={}),value['specification'])
        if phase in {'relation_draft','relation_repair'}:s['source_obligation_plan']=temporary['source_obligation_plan']
        if phase=='relation_repair':s['source_obligation_review']=temporary['source_obligation_review']
        return value
    def action(value,envelope,profile):
        result=old_action(value,envelope,profile)
        if result['tool'] in {'plan_relations','critique_relations'}:
            key=source.PLAN_KEY if result['tool']=='plan_relations' else source.REVIEW_KEY
            result['parameters'][key]=rows(result['tool'],result['parameters'],envelope['specification'],envelope['state']['requirements'])
        return result
    def measure(envelope,*args,**kwargs):
        # The inherited syntax-extreme fixture copies repair context to mapping.
        # Match the actual mapping context, which intentionally omits old reviews.
        if envelope['state'].get('phase')=='relation_mapping':
            envelope=copy.deepcopy(envelope)
            for key in (source.KEY,'normal_source_ids','source_obligation_plan','source_obligation_review'):
                envelope['state'].pop(key,None)
        return old_measure(envelope,*args,**kwargs)
    def host(value,profile,spec):
        return enrich(old_host(value,profile,spec),spec)
    with patch.object(socket.socket,'connect',reference.inherited.never_connect), \
         patch.object(staged,'staged_input',context),patch.object(reference,'action_for_policy',action), \
         patch.object(reference,'host_for_policy',host),patch.object(reference,'measure',measure):
        result=staged.run_report(args.normal_freeze)
    after=reference.implementation_hashes()
    audit_after={str(p):sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),Path(staged.__file__))}
    result.update(version='normal-source-capacity-v1',normal_source_review=source.POLICY,
        source_row_pressure={'items_per_fact_category':3,'base_text_characters':len(TEXT),
            'source_count':'all actual normal clauses and confirmed rule facts in each fixture'},
        implementation_sha256=after,audit_sha256=audit_after,implementation_unchanged=before==after and audit_hashes==audit_after)
    if before!=after or audit_hashes!=audit_after:result['mandatory_route_capacity_status']='NO_GO_IMPLEMENTATION_CHANGED'
    with args.output.open('x') as out:json.dump(result,out,ensure_ascii=False,indent=2);out.write('\n')
    print(json.dumps({k:result[k] for k in ('mandatory_route_capacity_status','required_payload_count','all_syntax_extremes_covered')}))
    return 0 if result['mandatory_route_capacity_status']=='GO_OFFLINE_CAPACITY_ONLY' else 2

if __name__=='__main__':raise SystemExit(main())
