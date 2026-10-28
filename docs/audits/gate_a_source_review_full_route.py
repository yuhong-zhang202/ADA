"""Whole zero-API route with actual files/Docker and explicit software reviewers."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch
from ada.domain import source_obligations as source
from docs.audits import gate_a_staging_full_route as staged
from tests.integration.test_source_obligations_handoff import source_action


def probe(output,*,docker=False,failure=None):
    reference=staged.reference;original=reference.original
    old_run=original.run;old_anchor=reference.anchor_action
    class Ledger(reference.StageLedger):
        def register_run(self,run_id,manifest):
            return super().register_run(run_id,dict(manifest,**{source.KEY:source.POLICY}))
    def run(src,model,tools,store,manifest,**kwargs):
        return old_run(src,model,tools,store,dict(manifest,**{source.KEY:source.POLICY}),**kwargs)
    def anchor(action,envelope):
        old_anchor(action,envelope)
        source_action(action,envelope)
    with patch.object(original,'run',run),patch.object(reference,'anchor_action',anchor), \
         patch.object(reference,'StageLedger',Ledger):
        result=staged.probe(output,docker=docker,failure=failure)
    result[source.KEY]=source.POLICY
    (Path(output)/'source-review-receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--docker',action='store_true')
    a=p.parse_args();r=probe(a.output,docker=a.docker)
    print(json.dumps({k:r[k] for k in ('api_calls','sandbox','milestones','fake_transport_calls','owner_responses','original_source_unchanged','external_data_checks')}))
