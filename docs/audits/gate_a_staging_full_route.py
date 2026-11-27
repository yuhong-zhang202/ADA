"""Zero-API staged route, real files and optional Docker, neutral model/reviews."""
import argparse
import copy
import json
from pathlib import Path
from unittest.mock import patch

from ada.domain.relation_staging import VERSION
from docs.audits import gate_a_reference_full_route as reference


def probe(output, *, docker=False, failure=None):
    original=reference.original
    old_post=original.ProbeTransport.post;old_run=original.run;old_probe=original.probe
    def run(source,model,tools,store,manifest,**kwargs):
        return old_run(source,model,tools,store,dict(manifest,relation_reasoning=VERSION),**kwargs)
    def post(self,cfg,payload):
        envelope=self.adapter.probe_envelope;state=envelope['state']
        if state.get('phase')=='relation_mapping':
            self.calls+=1;self.roles.append('ada');self.tools.append('select_relation_targets')
            action={'reason':original.LABEL,'parameters':{'selections':[
                [{'requirement_id':state['requirements'][0]['id'],'field':'description','index':None}]
                for _ in state['mapping_slots']]}}
            return {'model':cfg.model_id,'choices':[{'finish_reason':'stop',
                'message':{'content':json.dumps(action,ensure_ascii=False)}}],
                'usage':{'prompt_tokens':100,'completion_tokens':50}}
        result=old_post(self,cfg,payload)
        if state.get('phase')=='relation_repair':
            action=json.loads(result['choices'][0]['message']['content'])
            # The reference probe applies its explicit neutral critique fixture
            # before we switch the tool; no inference is performed by production.
            action['parameters'].pop('mappings')
            self.tools[-1]='revise_relation_content'
            result['choices'][0]['message']['content']=json.dumps(action,ensure_ascii=False)
        return result
    def review_anchor(action,envelope):
        tool=action['tool']
        if tool=='revise_relation_content':action['tool']='repair_relations'
        reference_anchor(action,envelope)
        action['tool']=tool
    reference_anchor=reference.anchor_action
    with patch.object(original,'run',run),patch.object(original.ProbeTransport,'post',post), \
         patch.object(reference,'anchor_action',review_anchor), \
         patch.object(original,'probe',lambda *a,**k:old_probe(*a,**k,expected_prefix_calls=12)):
        result=reference.probe(output,docker=docker,failure=failure)
    result.update(relation_reasoning=VERSION,paid_authorized=False)
    (Path(output)/'staging-receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--docker',action='store_true')
    args=parser.parse_args();result=probe(args.output,docker=args.docker)
    print(json.dumps({k:result[k] for k in ('label','api_calls','sandbox','milestones',
        'fake_transport_calls','owner_responses','original_source_unchanged')}))

if __name__=='__main__':main()
