"""Reference-policy software probe through real graph/files and optional Docker.

Uses the approved normal synthetic environment, scripted model and explicit fake
semantic reviewers. No original ledger, provider credential or evaluation read.
"""
import argparse
import copy
import json
from pathlib import Path
from unittest.mock import patch

from ada.domain.action_audit import SEPARATED
from ada.domain.mapping_representation import GROUPED
from ada.domain.reference_policy import ANCHORED
from ada.state.stage import StageLedger
from scripts import priority_delivery_offline_probe as original
from tests.integration.test_reference_policy_handoff import anchor_action


def probe(output, *, docker=False, failure=None):
    flags={'audit_policy':SEPARATED,'mapping_policy':GROUPED,'reference_policy':ANCHORED}
    original_run=original.run;original_post=original.ProbeTransport.post
    original_review=original.fixture_requirement_review
    reviews=[]
    class Adapter(original.ProbeAdapter):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.bind_audit_policy(SEPARATED);self.bind_mapping_policy(GROUPED)
            self.bind_reference_policy(ANCHORED)
    class Ledger(StageLedger):
        def register_run(self,run_id,manifest):
            return super().register_run(run_id,dict(manifest,**flags))
    def run(source,model,tools,store,manifest,**kwargs):
        return original_run(source,model,tools,store,dict(manifest,**flags),**kwargs)
    def post(self,cfg,payload):
        result=original_post(self,cfg,payload)
        action=json.loads(result['choices'][0]['message']['content'])
        # Reconstruct only the software fixture's constant tool for the transform.
        had_tool='tool' in action
        action['tool']=self.tools[-1]
        anchor_action(action,self.adapter.probe_envelope)
        if not had_tool:action.pop('tool')
        from ada.adapters.relation_representation import KEY, output_to_wire
        if KEY in self.adapter.probe_envelope['state']:
            action=output_to_wire(action,self.adapter.probe_envelope)
        result['choices'][0]['message']['content']=json.dumps(action,ensure_ascii=False)
        return result
    def review(source,store,knowledge,model):
        state=store.load();receipt=state['relation_critique_receipt']
        assert receipt['reference_policy']==ANCHORED
        assert receipt['findings'][0]['anchors']
        packet=original.delivery.review_packet(source,store,knowledge,model.original_request_reader)
        before=(list(model.ledger.db.iterdump()),list(store.connection.iterdump()))
        assert original.delivery.review_packet(source,store,knowledge,model.original_request_reader)==packet
        assert before==(list(model.ledger.db.iterdump()),list(store.connection.iterdump()))
        reviews.append({'reference_policy':ANCHORED,'read_only_replay_verified':True,
                        'full_anchor_receipt_retained':True})
        return original_review(source,store,knowledge,model)
    with patch.object(original,'ProbeAdapter',Adapter),patch.object(original,'StageLedger',Ledger), \
         patch.object(original,'run',run),patch.object(original.ProbeTransport,'post',post), \
         patch.object(original,'fixture_requirement_review',review):
        result=original.probe(output,docker=docker,failure=failure)
    result.update(reference_policy=ANCHORED,anchor_review_receipts=reviews)
    (Path(output)/'reference-receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--docker',action='store_true')
    args=parser.parse_args();result=probe(args.output,docker=args.docker)
    print(json.dumps({k:result[k] for k in ('label','api_calls','sandbox','milestones',
        'fake_transport_calls','owner_responses','original_source_unchanged','anchor_review_receipts')}))

if __name__=='__main__':main()
