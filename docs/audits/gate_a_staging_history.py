"""Read-only compatibility and budget receipt for the approved offline split.

The exact old freeze is admitted solely to this audit, never the production CLI.
Outputs contain counts/hashes only; no model text, source rows or secrets.
"""
from contextlib import closing
import argparse
import copy
import json
import socket
from pathlib import Path
from unittest.mock import patch

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.thin_contract import expand
from ada.agent.readiness import context, validate_correction_candidate
from ada.state import gate_a_delivery as delivery, priority_delivery_runtime as runtime
from scripts.mapping_history_compatibility import table_hashes

FREEZE='4b57a0ca7d5dd0c8ca35aa0d70861d8dd4a83f5a620c794984b8dfba7e29e53f'
FAILED_RUN='c0cc14caa8e84ef6a8c93fc58c8680f0'


def check(root,stage,runs,freeze_path,output):
    freeze=json.loads(freeze_path.read_bytes())
    if digest(freeze)!=FREEZE:raise ValueError('historical_freeze_changed')
    class NoTransport:
        def post(self,*a,**k):raise AssertionError('offline_history_no_transport')
    with closing(entry.ReadOnlyLedger(stage)) as ledger:
        before=table_hashes(ledger.db)
        contexts=entry.rebind_runs(ledger,freeze,runs,transport=NoTransport(),readonly=True)
        journals={key:table_hashes(ctx['store'].connection) for key,ctx in contexts.items()}
        try:
            ctx=next(c for c in contexts.values() if c['store'].run_id==FAILED_RUN)
            state=ctx['store'].load();events=ctx['store'].events();rid=FAILED_RUN+':ada:4'
            delivery._replay(ctx['source'],state,events,ctx['model'].original_request_reader,require_complete=False)
            adapter=ReadinessModel(ctx['model']._frozen_config(rid),NoTransport())
            adapter.interface_version='thin-contract-v1'
            for method,value in (('bind_audit_policy','action-audit-v2'),('bind_mapping_policy','mapping-groups-v1'),
                                  ('bind_reference_policy','requirement-anchors-v1')):getattr(adapter,method)(value)
            adapter.bind_knowledge(ctx['knowledge']);adapter.bind_thin_request(rid)
            envelope=context(ctx['source'],state);payload=adapter.project(envelope)
            binding=adapter._thin_bindings[rid];row=ledger.request(rid)
            assert digest(payload)==row['projection']
            def complete(value):
                raw=expand(json.dumps(value,ensure_ascii=False),binding,envelope,request_id=rid,
                    audit_policy=adapter.audit_policy,mapping_policy=adapter.mapping_policy,reference_policy=adapter.reference_policy)
                return validate_correction_candidate(json.loads(raw),copy.deepcopy(state),ctx['source'].specification)
            report=diagnose(json.loads(row['response']),json.loads(binding.schema_json),
                host_validate=complete,reference_policy=adapter.reference_policy)
            recorded=next(e['payload'] for e in events if e['kind']=='contract_diagnostics' and e['payload']['parent_request_id']==rid)
            assert json.loads(report.feedback_json)==recorded['report']
            snapshot=runtime.snapshot(ledger)
            current={k:snapshot[k] for k in ('runs','requests','occupied_micros','input_tokens','output_tokens')}
            assert current=={'runs':59,'requests':416,'occupied_micros':22960460,'input_tokens':2240410,'output_tokens':1261452}
            assert before==table_hashes(ledger.db)
            assert journals=={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
            try:entry.load_freeze(root,freeze_path)
            except ValueError as exc:assert str(exc)=='priority_freeze_changed'
            else:raise AssertionError('normal_cli_must_reject_old_freeze')
            result={'version':'staging-history-v1','status':'PASS_READONLY_COMPATIBILITY_ONLY',
                'implementation_sha256':digest(entry.implementation(root)),'old_freeze_sha256':FREEZE,
                'all_contexts_rebound':len(contexts),'original_ledger_tables_unchanged':True,
                'original_journals_unchanged':True,'normal_cli_old_freeze_rejected':True,
                'prior_interface_results_verified':7,'latest_failure_reproduced':state['stop_reason'],
                'latest_failure_error_count':report.total_errors,'latest_projection_sha256':digest(payload),
                'latest_diagnostic_sha256':digest(recorded),'stage':current,
                'request_status_counts':dict(ledger.db.execute('SELECT status,COUNT(*) FROM requests GROUP BY status')),
                'unknown_reserved_micros':sum(r['reserve_cost'] for r in snapshot['unknowns']),
                'stage_fingerprint':snapshot['ledger_fingerprint'],
                'model_api_calls':0,'paid_authorized':False,'gate_a_pass':False}
            with output.open('x') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
            return result
        finally:
            for ctx in contexts.values():ctx['store'].close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('root','stage','runs','freeze','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    def deny(*a,**k):raise AssertionError('offline_history_network_forbidden')
    with patch.object(socket.socket,'connect',deny):result=check(args.root,args.stage,args.runs,args.freeze,args.output)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
