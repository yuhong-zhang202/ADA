"""Read-only rebind/replay of the original ledger; no paid-window upgrade."""
from contextlib import closing
from pathlib import Path
import argparse
import json
import socket
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import priority_delivery_runtime as runtime,priority_admission as admission,gate_a_delivery as delivery
from scripts.mapping_history_compatibility import table_hashes

parser=argparse.ArgumentParser(description=__doc__)
for name in ('stage','runs','freeze','output'):parser.add_argument('--'+name,type=Path,required=True)
a=parser.parse_args()
frozen=json.loads(a.freeze.read_bytes())
if digest(frozen)!='2911c27b5cc7e7d5bd633e00c0968dcf213ee80389fe512c40a6ac9533087964':
    raise ValueError('historical_staging_freeze_changed')
class NoTransport:
    def post(self,*args,**kwargs):raise AssertionError('offline_history_no_transport')
def deny(*args,**kwargs):raise AssertionError('offline_network_forbidden')
with patch.object(socket.socket,'connect',deny),closing(entry.ReadOnlyLedger(a.stage)) as ledger:
    before=runtime.snapshot(ledger)
    contexts=entry.rebind_runs(ledger,frozen,a.runs,transport=NoTransport(),readonly=True)
    journals={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
    try:
        history=runtime.verify_history(ledger)
        results=[]
        for c in contexts.values():
            s=c['store'].load()
            if not c.get('case') and s and s.get('relation_plan'):
                delivery._replay(c['source'],s,c['store'].events(),c['model'].original_request_reader,require_complete=False)
                results.append({'run_id':c['store'].run_id,'stop_reason':s.get('stop_reason'),'model_calls':s.get('model_calls')})
        packet=admission.qualification_packet(ledger,read_only=True)
        assert packet['candidate_sha256']=='fd409f110e07ac04bf179c16b1e7cab5a847a7ca1b3325052c0421b168483b60'
        try:admission.qualification_evidence(ledger)
        except ValueError as exc:assert str(exc)=='priority_review_not_met_or_disputed'
        else:raise AssertionError('failed_semantic_review_was_admitted')
        assert before==runtime.snapshot(ledger)
        assert journals=={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
        receipt={'status':'PASS_READONLY_HISTORY_ONLY','model_api_calls':0,'original_ledger_unchanged':True,
            'original_journals_unchanged':True,'contexts_rebound':len(contexts),'replayed_relation_runs':results,
            'history':history,'latest_candidate_sha256':packet['candidate_sha256'],
            'latest_semantic_failure_preserved':True,'new_paid_window_authorized':False,
            'stage':{k:before[k] for k in ('runs','requests','occupied_micros','ledger_fingerprint')},
            'old_unknown_count':len(before['unknowns'])}
        with a.output.open('x') as out:json.dump(receipt,out,ensure_ascii=False,indent=2);out.write('\n')
        print(json.dumps(receipt,ensure_ascii=False))
    finally:
        for c in contexts.values():c['store'].close()
