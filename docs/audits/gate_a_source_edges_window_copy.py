"""Validate the actual approved transition on a fresh copy; no provider or Key.

Permission-denial negatives assume the approved ordinary macOS user. They are
not validated for identities that bypass mode bits; such environments need an
effective-denial check before interpreting the negative as a product result.
"""
from pathlib import Path
from contextlib import closing
import argparse
import copy
import hashlib
import json
import os
import shutil
import socket
import sqlite3
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical,digest
from ada.state import priority_delivery_runtime as runtime,priority_delivery_budget as policy
from ada.state.readiness_store import ReadinessStore
from ada.state.control import Reservation
from scripts.mapping_history_compatibility import table_hashes


def denied(call,contains):
    try:call()
    except (ValueError, PermissionError) as exc:
        if contains not in str(exc):raise
        return str(exc)
    raise AssertionError('expected_rejection_missing')


def main():
    if not __debug__:
        raise SystemExit('copy audit requires assertions enabled')
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('root','stage','runs','old-freeze','qualification','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(mode=0o700)
    interface=json.loads(entry.read_bytes(args.qualification/'interface-freeze.json'))
    assert digest(interface)=='c8ddbcddeacece1c65daa6d8fa73816d0acdf9a2e58abf5117be99e90c2b16f2'
    current=entry.implementation(args.root);prior=interface['implementation']
    changed={p for p in set(current)|set(prior) if current.get(p)!=prior.get(p)}
    assert changed=={'src/ada/cli_gate_a_priority.py','src/ada/state/priority_delivery_budget.py',
        'src/ada/state/priority_delivery_runtime.py','src/ada/state/source_edges_successor_budget.py',
        'src/ada/state/source_edges_successor_bridge.py','src/ada/state/priority_admission.py'}
    stage=args.output/'stage';stage.mkdir();runs=args.output/'runs'
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        before=runtime.snapshot(original)
        with sqlite3.connect(stage/'gate-a-issue30.sqlite') as target:original.db.backup(target)
    shutil.copytree(args.runs,runs)
    # New authorized grants, separate from the immutable preparation and software grants.
    grants=args.qualification/'paid-knowledge-grants.json'
    freeze=args.output/'freeze.json'
    prepared=entry.prepare_representation_successor(args.root,stage,freeze,args.old_freeze,args.runs,
        source_edges=True,case=args.qualification/'case.json',corpus=args.qualification/'knowledge/corpus.json',grants=grants)
    credential_name=entry.configuration(policy.QUALIFICATION).credential_ref[4:]
    # Only this network-disabled copy process substitutes the approved ledger and journal paths.
    with patch.object(runtime,'SELECTION_RUNS_DIRECTORY',runs.resolve()), patch.object(runtime,'SELECTION_LEDGER_PATH',stage/'gate-a-issue30.sqlite'):
        # The simulated review attestation applies only to these copied files.
        # The executable blocks both socket and provider transport before main.
        software_review={'code_sha256':digest(current), 'reviewed_commit':'a'*40,
                         'review_rollout_sha256':'b'*64, 'paid_execution':False}
        from ada.state import source_edges_successor_bridge as selection_bridge
        with closing(entry.ReadOnlyLedger(stage)) as reader:
            old_plan = reader.plan
        with closing(entry.StageLedger(stage, old_plan)) as ledger:
            frozen = entry.load_freeze(args.root, freeze)
            contexts = entry.rebind_runs(ledger, frozen, runs, validate=False, readonly=True)
            try:
                wrong_frozen = copy.deepcopy(frozen)
                wrong_frozen['source_edges_successor']['prior_snapshot'] = None
                wrong_binding = selection_bridge.bind(ledger,wrong_frozen,contexts)
                frozen_ledger = denied(lambda: ledger.amend_plan(
                    runtime.upgrade_source_edges_successor_plan(old_plan,before,wrong_binding,software_review),
                    runtime.SOURCE_EDGES_AUTHORIZATION), 'source_edges_successor_frozen_ledger_changed')
                assert runtime.snapshot(ledger) == before
                binding = selection_bridge.bind(ledger, frozen, contexts)
                binding['compatibility'] = [{'unit': row['unit']} for row in binding['compatibility']]
                changed_binding = denied(lambda: ledger.amend_plan(
                    runtime.upgrade_source_edges_successor_plan(old_plan, before, binding, software_review),
                    runtime.SOURCE_EDGES_AUTHORIZATION), 'source_edges_successor_host_binding_changed')
                assert runtime.snapshot(ledger) == before
                binding = selection_bridge.bind(ledger, frozen, contexts)
                assert binding['compatibility'][0]['new_provider_calls'] == 0
                binding['compatibility'][0]['new_provider_calls'] = False
                typed_binding = denied(lambda: ledger.amend_plan(
                    runtime.upgrade_source_edges_successor_plan(old_plan, before, binding, software_review),
                    runtime.SOURCE_EDGES_AUTHORIZATION), 'source_edges_successor_host_binding_changed')
                assert runtime.snapshot(ledger) == before
                binding = selection_bridge.bind(ledger, frozen, contexts)
                proposed = runtime.upgrade_source_edges_successor_plan(old_plan, before, binding, software_review)
                proposed['source_edges_successor']['baseline']['runs'] = float(before['runs'])
                with patch.object(entry,'require_selection_review',return_value=software_review), \
                        patch.object(runtime,'require_selection_execution'), \
                        patch.dict(os.environ,{credential_name:'SOFTWARE_COPY_ONLY'}):
                    typed_plan = denied(lambda: ledger.amend_plan(proposed, runtime.SOURCE_EDGES_AUTHORIZATION),
                                        'source_edges_successor_amendment_changed')
                assert runtime.snapshot(ledger) == before
            finally:
                for ctx in contexts.values():
                    ctx['store'].close()
        try:
            with entry.session(args.root,stage,freeze,args.output/'wrong-runs',execute=True,mutate=True,
                               run_unit=policy.QUALIFICATION):
                raise AssertionError('wrong run directory reached the writer')
        except PermissionError as exc:
            assert str(exc)=='selection_successor_original_runs_required'
        with patch.object(entry,'require_selection_review',side_effect=[software_review, PermissionError('copy_review_absent')]), \
                patch.dict(os.environ,{credential_name:'SOFTWARE_COPY_ONLY'}):
            try:
                with entry.session(args.root,stage,freeze,runs,execute=True,mutate=True,run_unit=policy.QUALIFICATION):
                    raise AssertionError('amendment reused the caller-provided proof')
            except PermissionError as exc:
                assert str(exc)=='copy_review_absent'
        with closing(entry.ReadOnlyLedger(stage)) as reader:
            assert runtime.snapshot(reader)==before
        with patch.object(entry,'require_selection_review',return_value=software_review), \
                patch.object(runtime,'require_selection_execution'), \
                patch.dict(os.environ,{credential_name:'SOFTWARE_COPY_ONLY'}), \
                entry.session(args.root,stage,freeze,runs,execute=True,mutate=True,
                              run_unit=policy.QUALIFICATION) as (ledger,frozen,contexts):
            plan,records,state=runtime._checked(ledger);future=policy.future_reservation(plan,records)
            assert state['accounted_micros']+future['protected_micros']==40822016
            assert future['protected_requests']==46 and len(contexts)==14
            assert ledger.plan['limits']['stage']==dict(calls=470,input_tokens=8772568,output_tokens=1861107,cost_micros=41000000)
            assert ledger.plan['max_runs']==64
            # Pure accounting rehearsal from the actual copied history. These
            # synthetic receipts never enter either ledger or business acceptance.
            simulated = copy.deepcopy(records)
            simulated_admissions = {'interfaces': 'a'*64}
            for unit in (policy.QUALIFICATION, policy.FULL):
                run = {'unit': unit, 'run_id': 'software-'+unit, 'requests': []}
                schedule = policy._schedule(unit, plan)
                for index, cap in enumerate(schedule):
                    role = 'owner' if unit == policy.FULL and index in (12, 15, 18, 21) else 'ada'
                    rid = run['run_id']+':'+str(index)
                    decision = policy.assess_admission(plan, simulated, unit=unit, run_id=run['run_id'],
                        request_id=rid, role=role, admissions=simulated_admissions)
                    if not run['requests']: simulated.append(run)
                    amount = policy.amount(cap)
                    row = {'id': rid, 'kind': 'ordinary', 'role': role, 'reservation': amount,
                           'status': 'SETTLED', 'actual_input': cap, 'actual_output': policy.OUTPUT,
                           'actual_cost': amount['cost_micros'], 'error': None}
                    run['requests'].append(row)
                    if index == 0:
                        row.update(error='host_contract_rejected', repair_eligible=True)
                        denied(lambda: policy.assess_admission(plan, simulated, unit=unit,
                            run_id=run['run_id'], request_id=rid+':next', admissions=simulated_admissions),
                            'failed_request_blocks_progress')
                        child = rid+':contract:1'
                        decision = policy.assess_admission(plan, simulated, unit=unit, run_id=run['run_id'],
                            request_id=child, kind='correction', target_request_id=rid,
                            correction_receipt_sha256='b'*64, admissions=simulated_admissions)
                        cap = policy.correction_cap(plan); amount = policy.amount(cap)
                        run['requests'].append(dict(id=child, kind='correction', role='ada',
                            reservation=amount, status='SETTLED', actual_input=cap, actual_output=policy.OUTPUT,
                            actual_cost=amount['cost_micros'], error=None, target_request_id=rid,
                            correction_receipt_sha256='b'*64))
                denied(lambda: policy.assess_admission(plan, simulated, unit=unit, run_id=run['run_id'],
                    request_id=run['run_id']+':extra', admissions=simulated_admissions), 'ordinary_slot_exhausted')
                if unit == policy.QUALIFICATION:
                    denied(lambda: policy.assess_admission(plan, simulated, unit=policy.FULL,
                        run_id='early-full', request_id='early-full:0', admissions=simulated_admissions),
                        'independent_qualification_required')
                    simulated_admissions['qualification'] = dict(decision='PASS', unresolved=0, material_findings=0,
                        candidate_sha256='c'*64, independent_reviews=['d'*64, 'e'*64])
            final = policy.validate_sequence(plan, simulated)
            assert final['accounted_micros'] == 40822016
            assert final['input_tokens'] == 8772568 and final['output_tokens'] == 1861107
            assert policy.future_reservation(plan, simulated)['protected_requests'] == 0
            assert all(ctx['store'].connection.execute('PRAGMA query_only').fetchone()[0] for ctx in contexts.values())
            historical={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
            old=contexts[policy.REPRESENTATION_RETIRED_QUALIFICATION]
            reviews=[json.loads(e['payload']['report_text'])['decision'] for e in old['store'].events()
                     if e['kind']=='priority_review_completed']
            assert reviews==['NOT_MET','NOT_MET']
            retired=contexts[policy.SOURCE_EDGES_RETIRED_QUALIFICATION]['store']
            assert retired.load()['stop_reason']=='INCOMPLETE_MODEL_nonrepairable_contract_error'
            old_request=ledger.request(retired.run_id+':ada:0')
            assert runtime.request_config(ledger,retired.run_id,old_request['id'])['max_input_tokens']==20000
            old_resume=denied(lambda:runtime.request_config(ledger,retired.run_id,retired.run_id+':ada:1'),
                              'historical_run_sealed')
            full_source,full_knowledge,_=entry.materials(frozen,policy.FULL)
            full=entry.manifest_for(ledger,frozen,policy.FULL,full_source,full_knowledge)
            early_full=denied(lambda:ledger.register_run('unadmitted-full',full),'qualification_incomplete')
            source,knowledge,case=entry.materials(frozen,policy.QUALIFICATION)
            manifest=entry.manifest_for(ledger,frozen,policy.QUALIFICATION,source,knowledge,case)
            assert manifest['normal_source_review']=='normal-source-review-v1'
            assert manifest['relation_representation']=='shared-context-source-edges-v3'
            from ada.agent.readiness import context
            from ada.state import reference_delivery,relation_reasoning
            projections=[]
            for unit,src,kn,m in ((policy.QUALIFICATION,source,knowledge,manifest),
                                  (policy.FULL,full_source,full_knowledge,full)):
                s={'manifest':m,'source_version':src.version,'phase':'requirement_analysis','requirements':[],
                   'evidence':[],'model_calls':0,'tool_calls':0,'discovered':False,'gate_denials':0,
                   'alignments':0,'pending_effect':False,'done':False}
                reference_delivery.initialize(s,kn);relation_reasoning.initialize(s)
                envelope=context(src,s)
                adapter=entry.ReadinessModel(entry.configuration(unit),entry.HTTPSJSONTransport())
                adapter.interface_version='thin-contract-v1'
                adapter.bind_audit_policy(m['audit_policy']);adapter.bind_mapping_policy(m['mapping_policy'])
                adapter.bind_reference_policy(m['reference_policy']);adapter.bind_knowledge(kn)
                adapter.bind_thin_request('offline-projection:ada:0');payload=adapter.project(envelope)
                body=canonical(payload);wire=len(json.dumps(payload,separators=(',',':')).encode())
                assert (len(body)+512)*10<=20000*9 and wire*10<=262144*9
                for forbidden in ('host-rubric','NOT_MET','priority_authorization','historical_tables','old_freeze'):
                    assert forbidden.encode() not in body
                projections.append({'unit':unit,'wire_bytes':wire,'conservative_input_tokens':len(body)+512,
                                    'projection_sha256':digest(payload),'host_history_absent':True})
            from ada.state.readiness_store import ReadOnlyReadinessStore
            with closing(ReadinessStore(runs)) as empty:
                empty_id = empty.run_id
            with closing(ReadOnlyReadinessStore(runs,empty_id)) as readonly:
                readonly_journal = denied(lambda:ledger.register_run(empty_id,manifest,store=readonly),
                                          'selection_successor_open_run_journal_required')
                assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
            with closing(ReadinessStore(runs)) as store:
                store.connection.execute('PRAGMA query_only=ON')
                query_only_journal = denied(lambda:ledger.register_run(store.run_id,manifest,store=store),
                                           'selection_successor_writable_run_journal_required')
                store.connection.close()
                store.connection = sqlite3.connect((store.directory/'state.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
                readonly_connection = denied(lambda:ledger.register_run(store.run_id,manifest,store=store),
                                             'selection_successor_writable_run_journal_required')
                assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
                store.connection.close()
                store.connection = sqlite3.connect(store.directory/'state.sqlite')
                store.directory.chmod(0o500)
                try:
                    readonly_directory = denied(lambda:ledger.register_run(store.run_id,manifest,store=store),
                                                'selection_successor_writable_run_journal_required')
                    assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
                    assert store.load() is None and not store.events()
                finally:
                    store.directory.chmod(0o700)
                invalid_id = denied(lambda:ledger.register_run(None,manifest),
                                    'selection_successor_invalid_run_id')
                store.save({'manifest': 'not_this_run'})
                stale_journal = denied(lambda:ledger.register_run(store.run_id,manifest,store=store),
                                       'selection_successor_new_run_journal_not_empty')
                store.connection.execute('DELETE FROM checkpoint')
                store.connection.commit()
                assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
                changed_manifest=denied(lambda:ledger.register_run(store.run_id,dict(manifest, source_version='wrong')),
                                        'registration_manifest_changed')
                assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
                with patch.dict(os.environ):
                    os.environ.pop(credential_name,None)
                    no_credential=denied(lambda:ledger.register_run(store.run_id,manifest),'credential_unavailable')
                assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
                missing_journal = denied(lambda:ledger.register_run('0'*32,manifest),
                                         'selection_successor_open_run_journal_required')
                assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==before['runs']
                ledger.register_run(store.run_id,manifest,store=store)
                ctx=entry.bind_context(ledger,frozen,store,policy.QUALIFICATION)
                assert ctx['source'].version==source.version
                rid=store.run_id+':ada:0'
                assert runtime.request_config(ledger,store.run_id,rid)['max_input_tokens']==20000
                new_restart=denied(lambda:ledger.register_run('second-qualification',manifest),'restart_forbidden')
                history=runtime.verify_history(ledger);plan_after=digest(ledger.plan)
                assert runtime.snapshot(ledger)['historical_tables']['requests']==before['historical_tables']['requests']
                # Only the copy receives a synthetic settlement. The priced slot and
                # settlement reuse go through the actual ledger, with transport disabled.
                reservation=Reservation(**policy.amount(20000))
                projection=projections[0]['projection_sha256']
                with ledger.sender_guard():
                    assert ledger.reserve(rid,store.run_id,'requirements','ada',projection,reservation) is None
                    assert ledger.settle(rid,{'input_tokens':10,'output_tokens':20},180,'SOFTWARE_COPY_ONLY')
                usage=ledger.usage()
                assert historical=={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
        reopened=entry.preflight(args.root,stage,freeze,runs)
        with patch.dict(os.environ), \
                patch.object(entry,'require_selection_review',side_effect=AssertionError('review journal reopened')):
            os.environ.pop(credential_name,None)
            assert credential_name not in os.environ
            with entry.session(args.root,stage,freeze,runs,execute=True,mutate=True,
                               run_unit=policy.QUALIFICATION,resume=True) as (ledger,_,contexts):
                current=contexts[policy.QUALIFICATION]['store'].run_id
                assert current==store.run_id and ledger.usage()==usage
                assert runtime.request_config(ledger,current,current+':ada:1')['max_input_tokens']==100000
                with ledger.sender_guard():
                    saved=ledger.reserve(rid,current,'requirements','ada',projection,reservation)
                assert saved['status']=='SETTLED' and saved['response']=='SOFTWARE_COPY_ONLY' and ledger.usage()==usage
                assert runtime.verify_history(ledger)==history
                assert historical=={key:table_hashes(contexts[key]['store'].connection) for key in historical}
                with patch.dict(os.environ,{credential_name:'SOFTWARE_COPY_ONLY'}):
                    software_send = denied(lambda: ledger.reserve(current+':ada:1',current,
                        'requirements','ada','0'*64,Reservation(**policy.amount(100000))),
                        'selection_successor_software_only')
                assert ledger.usage() == usage
        # Exercise the actual paid session, not only the outer shell checker.
        paid_resume_stops={}
        for label, fields in [('access_blocked',{'stop_reason':'ACCESS_BLOCKED'}),
                              ('pending_effect',{'pending_effect':True}), ('done',{'done':True})]:
            with closing(ReadinessStore(runs,current)) as stopped:
                stopped.save(dict(manifest=manifest,**fields))
            try:
                with patch.dict(os.environ,{credential_name:'SOFTWARE_COPY_ONLY'}), entry.session(args.root,stage,freeze,runs,execute=True,mutate=True,
                                   run_unit=policy.QUALIFICATION,resume=True):
                    raise AssertionError('stopped_paid_resume_allowed')
            except ValueError as exc:
                assert str(exc)=='source_edges_paid_resume_stopped'
                paid_resume_stops[label]=str(exc)
        with closing(ReadinessStore(runs,current)) as stopped:
            stopped.connection.execute('DELETE FROM checkpoint');stopped.connection.commit()
        # A different normal case cannot reuse the approved freeze, even if its hash is updated.
        tampered=json.loads(freeze.read_bytes())
        tampered['qualification']=tampered['source_edges_successor']['old_freeze']['qualification']
        bad=args.output/'changed-case-freeze.json';entry.write_new(bad,tampered,compact=True)
        changed_case=denied(lambda:entry.load_freeze(args.root,bad),'qualification_materials_changed')
        tampered=json.loads(freeze.read_bytes())
        tampered['qualification']['knowledge']['as_of']='2026-10-21'
        tampered['qualification']['knowledge'].pop('identity')
        bad=args.output/'changed-clock-freeze.json';entry.write_new(bad,tampered,compact=True)
        changed_clock=denied(lambda:entry.load_freeze(args.root,bad),'qualification_materials_changed')
        with closing(entry.ReadOnlyLedger(args.stage)) as original:
            assert runtime.snapshot(original)==before
        result={'status':'PASS_ORIGINAL_LEDGER_COPY_ONLY','model_api_calls':0,'original_unchanged':True,
            'original_fingerprint':before['ledger_fingerprint'],'prepared':prepared,'reopened':reopened,
            'future':future,'accounted_micros':state['accounted_micros'],'worst_total_micros':40822016,
            'history_chain':history,'new_plan_sha256':plan_after,'semantic_pass':False,
            'old_semantic_reports':reviews,'early_full_rejected':early_full,'changed_case_rejected':changed_case,
            'retired_resume_rejected':old_resume,'new_qualification_restart_rejected':new_restart,
            'changed_clock_without_identity_rejected':changed_clock,
            'full_46_request_worst_route_with_two_corrections_and_four_owner_slots_checked':True,
            'full_route_semantic_receipt_pure_software_only':True,
            'copy_only_review_attestation':True,'private_output_mode':oct(args.output.stat().st_mode & 0o777),
            'software_copy_new_reservation_rejected':software_send,
            'spending_boundary_mocked_only_for_offline_copy_positive_paths':True,
            'same_run_settled_slot_reused_without_second_charge':True,'synthetic_settlement_only_on_copy':True,
            'recovery_reuses_ledger_review_attestation':True,
            'recovery_without_api_credential':True,
            'actual_paid_session_stop_checks':paid_resume_stops,
            'registration_without_credential_rejected_without_writing':no_credential,
            'registration_with_changed_manifest_rejected_without_writing':changed_manifest,
            'amendment_without_independent_review_verification_rejected_without_writing':True,
            'amendment_with_mutated_binding_rejected_without_writing':changed_binding,
            'amendment_with_float_baseline_rejected_without_writing':typed_plan,
            'amendment_with_bool_binding_rejected_without_writing':typed_binding,
            'amendment_with_mismatched_frozen_snapshot_rejected_without_writing':frozen_ledger,
            'wrong_runs_directory_rejected_before_writer':True,
            'approved_ledger_and_runs_paths_substituted_only_inside_network_disabled_copy':True,
            'registration_without_open_journal_rejected_without_writing':missing_journal,
            'registration_with_null_id_rejected_without_writing':invalid_id,
            'registration_with_readonly_directory_rejected':readonly_directory,
            'registration_with_query_only_connection_rejected':query_only_journal,
            'registration_with_actual_readonly_connection_rejected':readonly_connection,
            'registration_with_readonly_journal_rejected_without_writing':readonly_journal,
            'registration_with_stale_checkpoint_rejected_without_writing':stale_journal,
            'historical_contexts_readonly':14,'historical_journals_unchanged':True,
            'actual_entry_initial_projections':projections,
            'frozen_business_implementation_unchanged':True,'authorized_plumbing_changes':sorted(changed),
            'case_sha256':hashlib.sha256(entry.read_bytes(args.qualification/'case.json')).hexdigest()}
        entry.write_new(args.output/'receipt.json',result)
        print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    def deny(*a,**k):raise AssertionError('offline_network_forbidden')
    with patch.object(socket.socket,'connect',deny),patch.object(entry.HTTPSJSONTransport,'post',deny):main()
