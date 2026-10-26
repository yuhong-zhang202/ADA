"""Read-only legacy reference replay; no new policy, migration or transport.

This separate audit accepts one published historical freeze solely for replay.
The production CLI must still reject its changed implementation hash. No source
row, model response, rubric or credential is exported; receipts contain hashes.
"""
import argparse
import copy
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import socket

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.thin_contract import expand
from ada.domain.action_audit import SEPARATED
from ada.domain.mapping_representation import GROUPED
from ada.domain.reference_policy import LEGACY,policy_from_manifest
from ada.state import mapping_successor_bridge as bridge
from ada.state import priority_delivery_runtime as runtime
from ada.state import priority_delivery_budget as budget
from scripts.mapping_history_compatibility import table_hashes

FREEZE_SHA256='9ebce6f773b143fbd3b80003cc99d1c5ed8955f5daea3e21b682e116a3c78da1'
FAILED_RUN='dd269a9c2d3945b0b5f150a7047cc2e8'
FAILED_MANIFEST='028ecd5610d4d4bc31d2606225a71712918afa557ddf51dce2c5ab629c117717'
EXPECTED={'requests':411,'runs':58,'occupied_micros':22748548,
          'input_tokens':2217370,'output_tokens':1240723}


class NoTransport:
    def post(self,*args,**kwargs):raise AssertionError('reference_history_transport_forbidden')


def validate_saved_freeze(value):
    if digest(value)!=FREEZE_SHA256:raise ValueError('published_mapping_freeze_changed')


def validate_snapshot(snapshot,statuses):
    if {key:snapshot.get(key) for key in EXPECTED}!=EXPECTED:
        raise ValueError('actual_stage_snapshot_changed')
    if statuses!={'SETTLED':409,'UNKNOWN':2}:raise ValueError('historical_status_changed')
    budget.check_unknowns(snapshot.get('unknowns'))


def files(stage,runs,freeze):
    paths=[(freeze,'saved-freeze.json')]
    paths += [(p,'stage/'+p.name) for p in stage.glob('gate-a-issue30.sqlite*')]
    for run_id in (*bridge.PINS,FAILED_RUN):
        folder=runs/run_id
        if folder.is_symlink() or not folder.is_dir():raise ValueError('historical_run_missing_or_symlink')
        for path in folder.rglob('*'):
            if path.is_symlink():raise ValueError('historical_file_symlink')
            if path.is_file():paths.append((path,'runs/'+run_id+'/'+str(path.relative_to(folder))))
    result={}
    for path,alias in paths:
        if any(p.is_symlink() for p in (path,*path.parents)):raise ValueError('historical_file_symlink')
        result[alias]={'bytes':path.stat().st_size,'sha256':sha256(path.read_bytes()).hexdigest()}
    return result


def latest_failure(ledger,ctx):
    from ada.agent.readiness import context,validate_correction_candidate
    from ada.adapters.public_contract_checks import diagnose
    from ada.state import gate_a_delivery
    state=ctx['store'].load();events=ctx['store'].events();rid=FAILED_RUN+':ada:3'
    if (digest(runtime._manifest(ledger,FAILED_RUN))!=FAILED_MANIFEST
            or policy_from_manifest(state['manifest'])!=LEGACY
            or state['manifest'].get('mapping_policy')!=GROUPED
            or state['manifest'].get('audit_policy')!=SEPARATED
            or state.get('done') is not True or state.get('phase')!='relation_critique'
            or state.get('model_calls')!=3
            or state.get('stop_reason')!='INCOMPLETE_MODEL_nonrepairable_contract_error'):
        raise ValueError('latest_failed_reference_checkpoint_changed')
    gate_a_delivery._replay(ctx['source'],state,events,ctx['model'].original_request_reader,require_complete=False)
    cfg=ctx['model']._frozen_config(rid)
    adapter=ReadinessModel(cfg,NoTransport());adapter.interface_version='thin-contract-v1'
    adapter.bind_audit_policy(SEPARATED);adapter.bind_mapping_policy(GROUPED);adapter.bind_reference_policy(LEGACY)
    if ctx['knowledge'] is not None:adapter.bind_knowledge(ctx['knowledge'])
    adapter.bind_thin_request(rid)
    envelope=context(ctx['source'],copy.deepcopy(state));payload=adapter.project(copy.deepcopy(envelope))
    binding=adapter._thin_bindings[rid];row=ledger.request(rid)
    if (row is None or row['status']!='SETTLED' or row['error'] is not None or row['projection']!=digest(payload)):
        raise ValueError('latest_failed_original_projection_changed')
    ctx['model']._check_frozen_request(row,cfg,payload)
    def complete(value):
        raw=expand(json.dumps(value,ensure_ascii=False),binding,envelope,request_id=rid,
                   audit_policy=SEPARATED,mapping_policy=GROUPED,reference_policy=LEGACY)
        return validate_correction_candidate(json.loads(raw),copy.deepcopy(state),ctx['source'].specification)
    report=json.loads(diagnose(json.loads(row['response']),json.loads(binding.schema_json),
                   host_validate=complete,reference_policy=LEGACY).feedback_json)
    recorded=[e['payload'] for e in events if e['kind']=='contract_diagnostics' and e['payload'].get('parent_request_id')==rid]
    if (len(recorded)!=1 or recorded[0]['report']!=report or report['total_errors']<1
            or recorded[0]['parent_raw_sha256']!=sha256(row['response'].encode()).hexdigest()
            or any(e['kind']=='priority_candidate_frozen' for e in events)):
        raise ValueError('latest_failed_original_diagnostic_changed')
    return {'run_id':FAILED_RUN,'request_id':rid,'manifest_sha256':FAILED_MANIFEST,
            'reference_policy':LEGACY,'mapping_policy':GROUPED,'audit_policy':SEPARATED,
            'accepted_prefix_replayed':3,'raw_response_sha256':sha256(row['response'].encode()).hexdigest(),
            'projection_sha256':digest(payload),'schema_sha256':digest(json.loads(binding.schema_json)),
            'diagnostic_sha256':digest(recorded[0]),'error_count':report['total_errors'],
            'terminal':state['stop_reason'],'original_failure_preserved':True,'new_policy_reinterpretation':False}


def check(root,stage,runs,freeze_path,output):
    if output.exists():raise ValueError('new_receipt_path_required')
    freeze=json.loads(entry.read_bytes(freeze_path,4194304))
    validate_saved_freeze(freeze)
    before_files=files(stage,runs,freeze_path);code=digest(entry.implementation(root))
    ledger=entry.ReadOnlyLedger(stage);contexts={};before_journals={};before_tables=table_hashes(ledger.db)
    report={'version':'gate-a-reference-history-readonly-v1','time_utc':datetime.now(timezone.utc).isoformat(),
            'status':'CHECKING','implementation_sha256':code,'script_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),
            'saved_freeze_sha256':FREEZE_SHA256,'model_api_calls':0,'new_authorization':False,
            'gate_a_pass':False,'new_provider_evidence':False}
    connect=socket.socket.connect
    def denied(*args,**kwargs):raise AssertionError('reference_history_network_forbidden')
    socket.socket.connect=denied;failure=None
    try:
        snapshot=runtime.snapshot(ledger)
        statuses=dict(ledger.db.execute('SELECT status,COUNT(*) FROM requests GROUP BY status'))
        validate_snapshot(snapshot,statuses)
        report['stage']={**EXPECTED,'status_counts':dict(statuses,PENDING=0),
            'plan_sha256':snapshot['plan_sha256'],'ledger_fingerprint':snapshot['ledger_fingerprint'],
            'unknowns_sha256':digest(snapshot['unknowns']),'unknown_reserved_micros':sum(r['reserve_cost'] for r in snapshot['unknowns'])}
        contexts=entry.rebind_runs(ledger,freeze,runs,transport=NoTransport(),validate=False,readonly=True)
        before_journals={key:table_hashes(ctx['store'].connection) for key,ctx in contexts.items()}
        if len(contexts)!=10:raise ValueError('ten_current_history_contexts_required')
        if ledger.db.execute('PRAGMA query_only').fetchone()[0]!=1 or any(
                ctx['store'].connection.execute('PRAGMA query_only').fetchone()[0]!=1 for ctx in contexts.values()):
            raise ValueError('readonly_connections_required')
        rebuilt=bridge.bind(ledger,freeze,contexts)
        runtime._checked(ledger);runtime._admissions(ledger)
        report['seven_original_interfaces']=rebuilt['compatibility']
        report['original_mapping_bridge_sha256']=digest(rebuilt)
        report['original_audit_bridge_sha256']=rebuilt['original_audit_bridge_sha256']
        report['prior_failed_qualifications']=[ledger.plan['audit_text_successor']['bridge']['failed_qualification'],rebuilt['failed_qualification']]
        report['latest_failed_qualification']=latest_failure(ledger,contexts[budget.QUALIFICATION])
        for ctx in contexts.values():
            if policy_from_manifest(runtime._manifest(ledger,ctx['store'].run_id))!=LEGACY:
                raise ValueError('legacy_reference_history_reinterpreted')
        try:entry.load_freeze(root,freeze_path)
        except ValueError as exc:
            if str(exc)!='priority_freeze_changed':raise
        else:raise ValueError('normal_cli_must_reject_code_drift')
        report['normal_cli_old_freeze_rejected']=True
        report['status']='PASS_READONLY_LEGACY_COMPATIBILITY_ONLY'
    except Exception as exc:
        failure=exc;report['status']='BLOCKED';report['error_type']=type(exc).__name__
        report['error_code']=str(exc) if str(exc).replace('_','').isalnum() else 'details_withheld'
    finally:
        report['ledger_tables_before']=before_tables;report['ledger_tables_after']=table_hashes(ledger.db)
        report['journal_tables_before']=before_journals
        report['journal_tables_after']={key:table_hashes(ctx['store'].connection) for key,ctx in contexts.items()}
        for ctx in contexts.values():ctx['store'].close()
        ledger.close();socket.socket.connect=connect
        report['files_before']=before_files;report['files_after']=files(stage,runs,freeze_path)
        report['original_files_unchanged']=report['files_before']==report['files_after']
        report['original_tables_unchanged']=(report['ledger_tables_before']==report['ledger_tables_after']
            and report['journal_tables_before']==report['journal_tables_after'])
        report['implementation_sha256_after']=digest(entry.implementation(root))
        report['implementation_stable']=code==report['implementation_sha256_after']
        if not report['original_files_unchanged'] or not report['original_tables_unchanged'] or not report['implementation_stable']:
            report['status']='BLOCKED_RECORD_OR_IMPLEMENTATION_CHANGED'
        report['limits']=['No new model input, provider result, policy migration, ledger amendment or acceptance.',
            'All ten run manifests retain content-references-v1; three failures remain failures.',
            'Standalone replay does not bypass normal production freeze validation or authorize a new run.']
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    if failure is not None:raise failure
    if report['status']!='PASS_READONLY_LEGACY_COMPATIBILITY_ONLY':raise ValueError(report['status'])
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('root','stage','runs','freeze','output'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();result=check(a.root,a.stage,a.runs,a.freeze,a.output)
    print(json.dumps({key:result[key] for key in ('status','implementation_sha256','model_api_calls',
          'original_files_unchanged','original_tables_unchanged','implementation_stable')},sort_keys=True))


if __name__=='__main__':main()
