"""Reconstruct the actual failed qualification without sending or repairing it."""
import argparse
import copy
import hashlib
import json
import socket
from pathlib import Path
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical,digest
from ada.adapters.contract_repair import prepare_plan,ContractRepairError
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.thin_contract import interpret
from ada.adapters.relation_representation import wire_diagnostics
from ada.agent.readiness import context,validate_correction_candidate
from ada.state import priority_delivery_budget as policy,priority_delivery_runtime as runtime
from ada.state import priority_admission as admission
from scripts.mapping_history_compatibility import table_hashes


def main():
    if not __debug__:
        raise RuntimeError('audit_requires_assertions_enabled')
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('root','stage','runs','freeze','output'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--run-id',required=True);a=p.parse_args()
    with entry.session(a.root,a.stage,a.freeze,a.runs) as (ledger,freeze,contexts):
        before=runtime.snapshot(ledger)
        ctx=contexts[policy.QUALIFICATION];store=ctx['store'];state=store.load()
        assert store.run_id==a.run_id
        journal=table_hashes(store.connection);events=store.events()
        rid=a.run_id+':ada:0';row=ledger.request(rid)
        assert ledger.db.execute('SELECT count(*) FROM requests WHERE run_id=?',(a.run_id,)).fetchone()[0]==1
        assert row['status']=='SETTLED' and row['error'] is None
        assert state['done'] and state['stop_reason']=='INCOMPLETE_MODEL_nonrepairable_contract_error'
        assert state['phase']=='relation_plan' and state['model_calls']==0
        envelope=context(ctx['source'],state)
        original=ctx['model'].original_request_reader(rid,envelope)
        adapter=ctx['model'].model;adapter.bind_thin_request(rid)
        payload=adapter.project(copy.deepcopy(envelope));binding=adapter._thin_bindings[rid]
        assert digest(payload)==row['projection']
        schema=json.loads(binding.schema_json)
        assert len(row['response'])<=65536 and row['actual_output']<=12288
        assert (len(canonical(payload))+512)*10<=20000*9
        transport_bytes=len(json.dumps(payload,separators=(',',':')).encode())
        assert transport_bytes*10<=262144*9
        def complete(value):
            raw,receipt=interpret(canonical(value).decode(),binding,envelope,request_id=rid,
                audit_policy=adapter.audit_policy,mapping_policy=adapter.mapping_policy,reference_policy=adapter.reference_policy)
            return wire_diagnostics(validate_correction_candidate(json.loads(raw),state,ctx['source'].specification,
                                    source=ctx['source']),receipt,binding)
        wire=json.loads(row['response'])
        diagnostic=diagnose(wire,schema,host_validate=complete,reference_policy=adapter.reference_policy,
                            representation='shared-context-selections-v2')
        report=json.loads(diagnostic.feedback_json)
        recorded=[e['payload'] for e in events if e['kind']=='contract_diagnostics']
        assert len(recorded)==1 and recorded[0]['report']==report
        assert recorded[0]['parent_request_id']==rid
        assert recorded[0]['parent_raw_sha256']==hashlib.sha256(row['response'].encode()).hexdigest()
        try:
            prepare_plan(run_id=a.run_id,parent_request_id=rid,parent_status='SETTLED',
                parent_raw=row['response'],snapshot_sha256=digest(envelope),report=diagnostic)
        except ContractRepairError as exc:
            assert str(exc)=='nonrepairable_contract_error'
        else:raise AssertionError('unexpected_correction_admission')
        try:admission.qualification_packet(ledger,read_only=True)
        except ValueError as exc:assert str(exc)=='priority_qualification_candidate_required'
        else:raise AssertionError('failed_plan_became_candidate')
        rejected={}
        for label,call in (
            ('resume_request',lambda:runtime.request_config(ledger,a.run_id,a.run_id+':ada:1')),
            ('new_qualification',lambda:runtime.register(ledger,ctx['manifest'])),
        ):
            try:call()
            except ValueError as exc:rejected[label]=str(exc)
            else:raise AssertionError('unexpected_window_reentry')
        src,kn,_=entry.materials(freeze,policy.FULL)
        assert policy.FULL not in contexts
        full=entry.manifest_for(ledger,freeze,policy.FULL,src,kn)
        try:runtime.register(ledger,full)
        except ValueError as exc:rejected['full_run']=str(exc)
        else:raise AssertionError('unexpected_full_admission')
        assert rejected == {'resume_request':'priority_audit_successor_terminal_run_sealed',
                            'new_qualification':'priority_run_restart_forbidden',
                            'full_run':'priority_qualification_incomplete'}
        ctx['source'].check_unchanged();ctx['knowledge'].check_current()
        assert runtime.snapshot(ledger)==before and table_hashes(store.connection)==journal
        host=json.loads(original['host_interpretation']['raw'])['parameters']
        operations={op['id']:op for op in host['plan']['operations']}
        mismatches=[{'source_id':r['source_id'],'operation_id':op,
                     'operation_basis_source_ids':operations[op]['basis']['source_ids']}
                    for r in host['source_obligations'] for op in r['operation_ids']
                    if r['source_id'] not in operations[op]['basis']['source_ids']]
        assert mismatches
        assert report['total_errors']==1 and report['errors'][0]['rule']=='normal_source_operation_basis'
        result={'version':'selection-qualification-actual-result-v1','status':state['stop_reason'],
            'run_id':a.run_id,'implementation_commit':'2dfd0bf6db5ea679778489e3ed014605a23399ca',
            'launch_commit':'36541b3bc9d6725ecc5010bf221b011a0f13a415','freeze_sha256':digest(freeze),
            'source_version':ctx['source'].version,'request_id':rid,'requests':1,'corrections':0,
            'accepted_model_actions':0,'final_candidate_exists':False,'independent_semantic_reviews':0,
            'full_run_started':False,'gate_a_pass':False,'new_api_cost_micros':row['actual_cost'],
            'actual_input_tokens':row['actual_input'],'actual_output_tokens':row['actual_output'],
            'read_limit_characters':65536,'response_characters':len(row['response']),
            'input_cap':20000,'output_cap':12288,'wire_bytes':transport_bytes,
            'conservative_input_tokens':len(canonical(payload))+512,'projection_sha256':row['projection'],
            'raw_response_sha256':recorded[0]['parent_raw_sha256'],'diagnostics_recomputed_exactly':report,
            'source_operation_basis_mismatches':mismatches,'limits_exceeded':False,'stops_rechecked':rejected,
            'source_unchanged':True,'ledger_and_journal_unchanged_by_audit':True,'audit_api_calls':0,
            'stage':{k:before[k] for k in ('requests','runs','occupied_micros','input_tokens','output_tokens','ledger_fingerprint','plan_sha256')},
            'statuses':dict(ledger.db.execute('SELECT status,count(*) FROM requests GROUP BY status').fetchall()),
            'unknown_reserved_micros':sum(v['reserve_cost'] for v in runtime.unknowns(ledger)),
            'case_use':'Now development evidence; not an independent case for a changed future interface.',
            'local_originals':{'run':str(store.directory),'freeze':str(a.freeze),'log':'.local/gate-a-selection-window-20261108/launch-25/qualification.json'}}
        entry.write_new(a.output,result)
        print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    def deny(*a,**k):raise AssertionError('readonly_audit_network_forbidden')
    with patch.object(socket.socket,'connect',deny),patch.object(entry.HTTPSJSONTransport,'post',deny):main()
