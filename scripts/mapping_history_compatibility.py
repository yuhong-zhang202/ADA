"""Read-only historical compatibility; never a runtime authorization bridge.

The saved freeze is validated against the published execution receipt, not
rewritten for current code. Production load_freeze still rejects changed code.
All ledger/journal connections are read-only and network is unconditionally denied.
"""
import argparse
import copy
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import socket
import tempfile

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest, canonical
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.thin_contract import expand, interpret
from ada.domain.action_audit import LEGACY, SEPARATED, action_json
from ada.domain.contracts import Action
from ada.domain.mapping_representation import GROUPED, STRICT, normalize, policy_from_manifest
from ada.state import audit_text_successor_bridge as bridge
from ada.state import priority_admission as admission
from ada.state import priority_delivery_budget as budget
from ada.state import priority_delivery_runtime as runtime
from scripts import priority_interface_preflight as probe


FROZEN_WORKFLOW='37eb43604e0172dc849577e0431668a6727ec8f90a5216e4849040e6d579f861'
NEW_FAILED_RUN='f950c3e0b5f1482283d6a8219b263dd6'


def table_hashes(connection):
    return {name:digest(connection.execute('SELECT * FROM "'+name.replace('"','""')+
                                          '" ORDER BY rowid').fetchall())
            for name, in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()}


def file_hashes(ledger_directory,runs,freeze):
    paths=[freeze,*ledger_directory.glob('gate-a-issue30.sqlite*')]
    for run_id in (*bridge.PINS,NEW_FAILED_RUN):
        directory=runs/run_id
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError('historical_run_directory_missing_or_symlink')
        paths.extend(p for p in directory.rglob('*') if p.is_file())
    result={}
    for path in sorted(set(paths)):
        if path.is_symlink():raise ValueError('historical_file_symlink')
        result[str(path)]={'bytes':path.stat().st_size,'sha256':sha256(path.read_bytes()).hexdigest()}
    return result


class NoTransport:
    def post(self,*args,**kwargs):
        raise AssertionError('historical_compatibility_cannot_send')


def verify_new_failed(ledger,ctx):
    """Replay the failed raw proposal under its actual strict mapping contract."""
    from ada.agent.readiness import context, validate_correction_candidate
    from ada.adapters.public_contract_checks import diagnose
    state=ctx['store'].load();rid=NEW_FAILED_RUN+':ada:1'
    if (state.get('done') is not True or state.get('phase')!='relation_draft'
            or state.get('model_calls')!=1 or state.get('stop_reason')!=
            'INCOMPLETE_MODEL_nonrepairable_contract_error'
            or policy_from_manifest(state['manifest'])!=STRICT):
        raise ValueError('new_failed_qualification_changed')
    cfg=ctx['model']._frozen_config(rid);adapter=ReadinessModel(cfg,NoTransport())
    adapter.interface_version='thin-contract-v1';adapter.bind_audit_policy(SEPARATED)
    adapter.bind_mapping_policy(STRICT);adapter.bind_knowledge(ctx['knowledge'])
    adapter.bind_thin_request(rid);envelope=context(ctx['source'],copy.deepcopy(state))
    payload=adapter.project(copy.deepcopy(envelope));binding=adapter._thin_bindings[rid]
    row=ledger.request(rid)
    if row is None or row['status']!='SETTLED' or row['error'] is not None or digest(payload)!=row['projection']:
        raise ValueError('new_failed_original_payload_changed')
    ctx['model']._check_frozen_request(row,cfg,payload)
    def complete(candidate):
        raw=expand(json.dumps(candidate,ensure_ascii=False),binding,envelope,
                   request_id=rid,audit_policy=SEPARATED,mapping_policy=STRICT)
        return validate_correction_candidate(json.loads(raw),copy.deepcopy(state),ctx['source'].specification)
    report=json.loads(diagnose(json.loads(row['response']),json.loads(binding.schema_json),
                               host_validate=complete).feedback_json)
    records=[e['payload'] for e in ctx['store'].events() if e['kind']=='contract_diagnostics'
             and e['payload'].get('parent_request_id')==rid]
    if (len(records)!=1 or records[0]['report']!=report or report['total_errors']<1
            or records[0]['parent_raw_sha256']!=sha256(row['response'].encode()).hexdigest()):
        raise ValueError('new_failed_original_diagnostic_changed')
    if any(e['kind']=='priority_candidate_frozen' for e in ctx['store'].events()):
        raise ValueError('failed_qualification_was_promoted')
    return {'run_id':NEW_FAILED_RUN,'request_id':rid,'stop_reason':state['stop_reason'],
            'mapping_policy':STRICT,'done':True,'accepted_model_proposals':1,
            'raw_response_sha256':sha256(row['response'].encode()).hexdigest(),
            'projection_sha256':digest(payload),'schema_sha256':digest(json.loads(binding.schema_json)),
            'diagnostic_sha256':digest(records[0]),'original_failure_preserved':True,
            'counterfactual_grouping_is_acceptance':False}


def compatibility(ledger,contexts,packet):
    rows=[]
    for item in packet['items']:
        unit=item['unit'];ctx=contexts[unit];case=ctx['case'];rid=item['request_id']
        original=ctx['model'].original_request_reader(rid,copy.deepcopy(case.envelope))
        if original.get('offline_fixture') or original['run_id']!=ctx['store'].run_id:
            raise ValueError('actual_original_required')
        original_value=json.loads(original['host_interpretation']['raw'])
        old_action=Action.parse(original_value)
        checked=case.check(old_action,copy.deepcopy(case.envelope))
        if checked['errors']:raise ValueError('original_success_interface_check_failed')
        canonical_value,receipt=normalize(original_value,GROUPED)
        new_action=Action.parse(canonical_value,audit_policy=SEPARATED)
        new_case=probe.build(unit,audit_policy=SEPARATED)
        if new_case.envelope!=case.envelope or new_case.source._contents()!=case.source._contents():
            raise ValueError('detached_normal_business_materials_changed')
        if new_action!=old_action or new_case.check(new_action,new_case.envelope)['errors']:
            raise ValueError('mapping_new_contract_incompatible')
        old_effect=bridge._business_effect(case,old_action)
        new_effect=bridge._business_effect(new_case,new_action)
        if old_effect!=new_effect:raise ValueError('mapping_business_or_authority_changed')
        # New payload/schema are detached compatibility evidence, not historical
        # provider input. The corrected fourth result is projected as an ordinary
        # accepted Action only after its actual raw parent+child chain was checked.
        adapter=probe.configure_adapter(probe._offline_adapter(SEPARATED),unit)
        adapter.bind_mapping_policy(GROUPED);adapter.bind_thin_request(rid)
        new_payload=adapter.project(copy.deepcopy(new_case.envelope))
        binding=adapter._thin_bindings[rid]
        wire=probe._wire(old_action,binding,audit_policy=SEPARATED)
        host,wire_receipt=interpret(canonical(wire).decode(),binding,new_case.envelope,
            request_id=rid,audit_policy=SEPARATED,mapping_policy=GROUPED)
        if json.loads(host)!=canonical_value or wire_receipt!=receipt:
            raise ValueError('mapping_detached_wire_roundtrip_changed')
        rows.append({'unit':unit,'request_id':rid,'historical_audit_policy':LEGACY,
            'historical_mapping_policy':STRICT,'detached_audit_policy':SEPARATED,
            'detached_mapping_policy':GROUPED,'raw_response_sha256':sha256(original['response'].encode()).hexdigest(),
            'original_request_sha256':digest({k:v for k,v in original.items() if k!='host_interpretation'}),
            'original_projection_sha256':original['projection'],
            'original_binding_sha256':digest(original['host_interpretation']['thin_binding']),
            'original_action_sha256':digest(original_value),'canonical_action_sha256':digest(canonical_value),
            'normalization_receipt_sha256':digest(receipt),'grouping_changed_representation':original_value!=canonical_value,
            'detached_schema_sha256':digest(new_payload['response_format']),
            'detached_payload_sha256':digest(new_payload),'detached_binding_sha256':digest(asdict(binding)),
            'business_effect_sha256':digest(old_effect),'business_and_authority_equivalent':True,
            'new_provider_calls':0,'new_provider_compliance_established':False,
            'corrected_parent_child_verified':rid.endswith(':contract:1')})
    if [r['unit'] for r in rows]!=list(budget.COMPATIBILITY):raise ValueError('seven_interfaces_required')
    return rows


def check(root,ledger_directory,runs,freeze_path,output):
    freeze=json.loads(entry.read_bytes(freeze_path,4194304))
    if digest(freeze)!=FROZEN_WORKFLOW:raise ValueError('published_saved_freeze_changed')
    before_files=file_hashes(ledger_directory,runs,freeze_path)
    ledger=entry.ReadOnlyLedger(ledger_directory);contexts={};before_journals={}
    before_tables=table_hashes(ledger.db)
    receipt={'version':'mapping-history-compatibility-v1','time_utc':datetime.now(timezone.utc).isoformat(),
        'status':'CHECKING','paid_authorized':False,'gate_a_pass':False,'model_api_calls':0,
        'new_provider_evidence':False,'saved_freeze_sha256':digest(freeze),
        'current_implementation_sha256':digest(entry.implementation(root)),
        'saved_implementation_sha256':digest(freeze['code'])}
    failure=None
    try:
        snapshot=runtime.snapshot(ledger)
        if (snapshot['requests'],snapshot['runs'],snapshot['occupied_micros'])!=(407,57,22579296):
            raise ValueError('expected_unchanged_actual_stage_snapshot_required')
        receipt['stage']={k:snapshot[k] for k in ('requests','runs','occupied_micros','input_tokens',
                                                'output_tokens','plan_sha256','ledger_fingerprint','unknowns')}
        contexts=entry.rebind_runs(ledger,freeze,runs,transport=NoTransport(),readonly=True,validate=False)
        before_journals={key:table_hashes(value['store'].connection) for key,value in contexts.items()}
        receipt['all_journals_query_only']=all(v['store'].connection.execute('PRAGMA query_only').fetchone()[0]==1
                                             for v in contexts.values())
        receipt['ledger_query_only']=ledger.db.execute('PRAGMA query_only').fetchone()[0]==1
        historical_bridge=bridge.bind(ledger,freeze,contexts)
        receipt['original_audit_bridge_exact_match']=True
        receipt['original_audit_bridge_sha256']=digest(historical_bridge)
        receipt['old_failed_qualification']=historical_bridge['failed_qualification']
        packet=admission.interface_packet(ledger)
        receipt['original_interface_packet_sha256']=digest(packet)
        receipt['compatibility']=compatibility(ledger,contexts,packet)
        receipt['new_failed_qualification']=verify_new_failed(ledger,contexts[budget.QUALIFICATION])
        # Do not alter the freeze or bypass the actual entry point. Its normal
        # current-code check must still reject this saved historical freeze.
        try:entry.load_freeze(root,freeze_path)
        except ValueError as exc:
            if str(exc)!='priority_freeze_changed':raise
            receipt['normal_cli_old_freeze_rejected']='priority_freeze_changed'
        else:raise ValueError('expected_current_code_freeze_mismatch_missing')
        generated={}
        for unit in (budget.QUALIFICATION,budget.FULL):
            source,knowledge,case=entry.materials(freeze,unit)
            manifest=entry.manifest_for(ledger,freeze,unit,source,knowledge,case)
            generated[unit]=policy_from_manifest(manifest)
        if set(generated.values())!={STRICT}:raise ValueError('paid_cli_unexpected_grouped_manifest')
        receipt['paid_cli_generated_mapping_policies']=generated
        receipt['status']='READ_ONLY_HISTORICAL_COMPATIBILITY_PASS_NOT_PROVIDER_OR_GATE_A_PASS'
    except Exception as exc:
        failure=exc;receipt['status']='BLOCKED';receipt['error_type']=type(exc).__name__
        receipt['error']=str(exc)[:200]
    finally:
        receipt['ledger_table_hashes_before']=before_tables
        receipt['ledger_table_hashes_after']=table_hashes(ledger.db)
        receipt['journal_table_hashes_before']=before_journals
        receipt['journal_table_hashes_after']={key:table_hashes(value['store'].connection)
                                               for key,value in contexts.items()}
        for ctx in contexts.values():ctx['store'].close()
        ledger.close()
        after_files=file_hashes(ledger_directory,runs,freeze_path)
        receipt['record_file_hashes_before']=before_files;receipt['record_file_hashes_after']=after_files
        receipt['all_original_record_files_unchanged']=before_files==after_files
        receipt['all_original_ledger_tables_unchanged']=before_tables==receipt['ledger_table_hashes_after']
        receipt['all_original_journal_tables_unchanged']=before_journals==receipt['journal_table_hashes_after']
        receipt['implementation_sha256_after']=digest(entry.implementation(root))
        receipt['implementation_stable_during_check']=(receipt['current_implementation_sha256']
                                                       ==receipt['implementation_sha256_after'])
        if (not receipt['all_original_record_files_unchanged'] or not receipt['all_original_ledger_tables_unchanged']
                or not receipt['all_original_journal_tables_unchanged']):
            receipt['status']='BLOCKED_ORIGINAL_RECORD_CHANGE_OBSERVED'
        elif not receipt['implementation_stable_during_check']:
            receipt['status']='BLOCKED_IMPLEMENTATION_CHANGED_DURING_CHECK'
        receipt['limits']=['No new paid authorization, run, migration, request, approval or sandbox action.',
            'Seven successful old responses establish compatibility only; no evidence that a new model follows grouped prompts.',
            'Both failed qualifications retain original failure, raw response, usage and diagnostic; neither is accepted.',
            'Normal production freeze validation is not bypassed; this standalone checker is not an execution path.']
        output.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    if failure is not None:raise failure
    if receipt['status'].startswith('BLOCKED'):raise ValueError(receipt['status'])
    return receipt


def require_same_implementation(original,*replays):
    """Every replay must match the original check, not only the other copies."""
    expected=original.get('current_implementation_sha256')
    if not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):
        raise ValueError('original_implementation_identity_required')
    if any(replay.get('current_implementation_sha256')!=expected for replay in replays):
        raise ValueError('implementation_changed_since_original_check')
    return expected


def copied_rehearsal(root,ledger_directory,runs,freeze_path,original_report,output):
    """Copy only specified runtime records, then twice reopen them read-only.

    This does not rehearse or implement a future authorization migration. Normal
    business materials stay at their original read-only freeze-bound paths.
    """
    raw=original_report.read_bytes();original=json.loads(raw)
    if original['status']!='READ_ONLY_HISTORICAL_COMPATIBILITY_PASS_NOT_PROVIDER_OR_GATE_A_PASS':
        raise ValueError('successful_original_readonly_receipt_required')
    require_same_implementation(original,{'current_implementation_sha256':digest(entry.implementation(root))})
    before=file_hashes(ledger_directory,runs,freeze_path)
    if before!=original['record_file_hashes_after']:
        raise ValueError('original_records_changed_before_copy')
    if set(ledger_directory.glob('gate-a-issue30.sqlite*'))!={ledger_directory/'gate-a-issue30.sqlite'}:
        raise ValueError('sqlite_sidecar_requires_coherent_copy_review')
    for run_id in (*bridge.PINS,NEW_FAILED_RUN):
        for path in (runs/run_id).rglob('*'):
            if (not path.is_file() or path.is_symlink() or
                    not re.fullmatch(r'(state\.sqlite|run\.lock|report\.json|report-[0-9a-f]{64}\.json)',path.name)):
                raise ValueError('copy_scope_contains_unapproved_file')
    copy_root=Path(tempfile.mkdtemp(prefix='ada-mapping-record-copy-',dir='/private/tmp'))
    copy_ledger=copy_root/'stage';copy_ledger.mkdir()
    copy_runs=copy_root/'runs';copy_runs.mkdir()
    shutil.copy2(ledger_directory/'gate-a-issue30.sqlite',copy_ledger/'gate-a-issue30.sqlite')
    for run_id in (*bridge.PINS,NEW_FAILED_RUN):
        shutil.copytree(runs/run_id,copy_runs/run_id,copy_function=shutil.copy2)
    first_path=copy_root/'first-replay.json';second_path=copy_root/'reopened-replay.json'
    first=check(root,copy_ledger,copy_runs,freeze_path,first_path)
    second=check(root,copy_ledger,copy_runs,freeze_path,second_path)
    require_same_implementation(original,first,second)
    after=file_hashes(ledger_directory,runs,freeze_path)
    source=entry.ReadOnlyLedger(ledger_directory)
    try:source_tables=table_hashes(source.db)
    finally:source.close()
    if (before!=after or source_tables!=original['ledger_table_hashes_after']
            or source_tables!=first['ledger_table_hashes_before']
            or source_tables!=second['ledger_table_hashes_after']
            or original['journal_table_hashes_after']!=first['journal_table_hashes_before']
            or original['journal_table_hashes_after']!=second['journal_table_hashes_after']):
        raise ValueError('copied_or_original_record_tables_changed')
    file_equivalence=[]
    for text,value in before.items():
        path=Path(text)
        if path==freeze_path:
            continue
        if path.is_relative_to(runs):
            relative=path.relative_to(runs);other=copy_runs/relative;alias='RUNS/'+str(relative)
        elif path.is_relative_to(ledger_directory):
            relative=path.relative_to(ledger_directory);other=copy_ledger/relative;alias='STAGE/'+str(relative)
        else:raise ValueError('copy_source_scope_changed')
        observed={'bytes':other.stat().st_size,'sha256':sha256(other.read_bytes()).hexdigest()}
        if value!=observed:raise ValueError('copied_runtime_file_changed')
        file_equivalence.append({'relative_record':alias,'original':value,'copy_after_two_reopens':observed})
    aliases={str(freeze_path):'SAVED_FREEZE',str(ledger_directory):'ORIGINAL_LEDGER',str(runs):'ORIGINAL_RUNS',
             str(copy_ledger):'COPY_LEDGER',str(copy_runs):'COPY_RUNS'}
    def sanitized(value):
        if isinstance(value,dict):return {sanitized(k):sanitized(v) for k,v in value.items()}
        if isinstance(value,list):return [sanitized(v) for v in value]
        if isinstance(value,str):
            for old,new in sorted(aliases.items(),key=lambda item:-len(item[0])):
                value=value.replace(old,new)
        return value
    result={'version':'mapping-history-and-copy-rehearsal-v1',
        'status':'PASS_READONLY_COMPATIBILITY_AND_COPY_REOPEN_NOT_GATE_A',
        'time_utc':datetime.now(timezone.utc).isoformat(),'model_api_calls':0,
        'original_stage_write':False,'migration_attempted':False,'future_migration_implemented':False,
        'paid_authorized':False,'new_provider_evidence':False,'gate_a_pass':False,
        'scope':'Original SQLite plus exactly nine run directories; no credentials, rubric or evaluation answers copied.',
        'original_local_receipt':{'name':original_report.name,'sha256':sha256(raw).hexdigest()},
        'copy_local_receipts':[
            {'name':first_path.name,'sha256':sha256(first_path.read_bytes()).hexdigest()},
            {'name':second_path.name,'sha256':sha256(second_path.read_bytes()).hexdigest()}],
        'original':sanitized(original),'copy_first_replay':sanitized(first),'copy_second_reopen':sanitized(second),
        'copied_record_file_equivalence':file_equivalence,
        'source_file_hashes_before_copy':sanitized(before),'source_file_hashes_after_copy_replays':sanitized(after),
        'source_files_unchanged':before==after,'source_and_copy_tables_identical':True,
        'source_and_copy_journal_tables_identical':True,'new_copy_requests':0,'new_copy_runs':0,
        'failures_remain_terminal':[bridge.FAILED_QUALIFICATION,NEW_FAILED_RUN],
        'source_ledger_tables_after_rehearsal':source_tables,
        'limits':['Historical responses were already canonical; seven compatible old results do not prove new provider use of grouped rows.',
            'Copies verify reconstruction and reopening only. No authorization migration, new run or budget reservation was attempted.',
            'Synthetic neutral integration tests cover new grouped rows separately; model semantics and actual Gate A acceptance remain unproven.']}
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'status':result['status'],'interfaces':7,'copied_runs':9,
        'copy_replays':2,'new_requests':0,'model_api_calls':0,'report':str(output),
        'local_copy_root':str(copy_root)}))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('ledger-directory','runs','freeze','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--copy-rehearsal-from',type=Path)
    args=parser.parse_args()
    if args.output.exists():raise ValueError('new_report_path_required')
    socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(AssertionError('network_forbidden'))
    if args.copy_rehearsal_from is not None:
        copied_rehearsal(Path(__file__).resolve().parents[1],args.ledger_directory.resolve(),
            args.runs.resolve(),args.freeze.resolve(),args.copy_rehearsal_from.resolve(),args.output.resolve())
        return
    result=check(Path(__file__).resolve().parents[1],args.ledger_directory.resolve(),
                 args.runs.resolve(),args.freeze.resolve(),args.output.resolve())
    print(json.dumps({'status':result['status'],'interfaces':len(result['compatibility']),
        'model_api_calls':0,'unchanged':result['all_original_record_files_unchanged']
            and result['all_original_ledger_tables_unchanged'],'report':str(args.output)}))


if __name__=='__main__':main()
