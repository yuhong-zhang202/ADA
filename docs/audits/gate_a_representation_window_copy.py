"""Validate the actual approved transition on a fresh copy; no provider or Key."""
from pathlib import Path
from contextlib import closing
import argparse
import hashlib
import json
import shutil
import socket
import sqlite3
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical,digest
from ada.state import priority_delivery_runtime as runtime,priority_delivery_budget as policy
from ada.state.readiness_store import ReadinessStore
from scripts.mapping_history_compatibility import table_hashes


def denied(call,contains):
    try:call()
    except ValueError as exc:
        if contains not in str(exc):raise
        return str(exc)
    raise AssertionError('expected_rejection_missing')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('root','stage','runs','old-freeze','qualification','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();args.output.mkdir()
    interface=json.loads(entry.read_bytes(args.qualification/'interface-freeze.json'))
    assert digest(interface)=='d6b8506c31e3c3f1b5c06a1606534768d6b77df8ebb52bd262fa8c6f550650eb'
    current=entry.implementation(args.root);prior=interface['implementation']
    changed={p for p in set(current)|set(prior) if current.get(p)!=prior.get(p)}
    assert changed=={'src/ada/cli_gate_a_priority.py','src/ada/state/priority_delivery_budget.py',
        'src/ada/state/priority_delivery_runtime.py','src/ada/state/representation_successor_budget.py',
        'src/ada/state/representation_successor_bridge.py'}
    stage=args.output/'stage';stage.mkdir();runs=args.output/'runs'
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        before=runtime.snapshot(original)
        with sqlite3.connect(stage/'gate-a-issue30.sqlite') as target:original.db.backup(target)
    shutil.copytree(args.runs,runs)
    # New authorized grants, separate from the immutable preparation and software grants.
    grants=args.output/'authorized-grants.json'
    entry.write_new(grants,{'version':'knowledge-grants-v1','documents':{
        name:{'local_roles':['ada'],'cloud_roles':['ada']} for name in ('analysis-method','enterprise-rules')}})
    freeze=args.output/'freeze.json'
    prepared=entry.prepare_representation_successor(args.root,args.stage,freeze,args.old_freeze,args.runs,
        case=args.qualification/'case.json',corpus=args.qualification/'knowledge/corpus.json',grants=grants)
    with entry.session(args.root,stage,freeze,runs,execute=True,mutate=True) as (ledger,frozen,contexts):
        plan,records,state=runtime._checked(ledger);future=policy.future_reservation(plan,records)
        assert state['accounted_micros']+future['protected_micros']==40706380
        assert future['protected_requests']==46 and len(contexts)==12
        assert ledger.plan['limits']['stage']==dict(calls=468,input_tokens=8767170,output_tokens=1848002,cost_micros=41000000)
        assert ledger.plan['max_runs']==62
        assert all(ctx['store'].connection.execute('PRAGMA query_only').fetchone()[0] for ctx in contexts.values())
        historical={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
        old=contexts[policy.REPRESENTATION_RETIRED_QUALIFICATION]
        reviews=[json.loads(e['payload']['report_text'])['decision'] for e in old['store'].events()
                 if e['kind']=='priority_review_completed']
        assert reviews==['NOT_MET','NOT_MET']
        full_source,full_knowledge,_=entry.materials(frozen,policy.FULL)
        full=entry.manifest_for(ledger,frozen,policy.FULL,full_source,full_knowledge)
        early_full=denied(lambda:ledger.register_run('unadmitted-full',full),'qualification_incomplete')
        source,knowledge,case=entry.materials(frozen,policy.QUALIFICATION)
        manifest=entry.manifest_for(ledger,frozen,policy.QUALIFICATION,source,knowledge,case)
        assert manifest['normal_source_review']=='normal-source-review-v1'
        assert manifest['relation_representation']=='shared-context-fields-v1'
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
        with closing(ReadinessStore(runs)) as store:
            ledger.register_run(store.run_id,manifest)
            ctx=entry.bind_context(ledger,frozen,store,policy.QUALIFICATION)
            assert ctx['source'].version==source.version
            assert runtime.request_config(ledger,store.run_id,store.run_id+':ada:0')['max_input_tokens']==20000
        history=runtime.verify_history(ledger);plan_after=digest(ledger.plan)
        assert runtime.snapshot(ledger)['historical_tables']['requests']['sha256']==before['historical_tables']['requests']['sha256']
        assert historical=={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
    reopened=entry.preflight(args.root,stage,freeze,runs)
    # A different normal case cannot reuse the approved freeze, even if its hash is updated.
    tampered=json.loads(freeze.read_bytes())
    tampered['qualification']=tampered['representation_successor']['old_freeze']['qualification']
    bad=args.output/'changed-case-freeze.json';entry.write_new(bad,tampered,compact=True)
    changed_case=denied(lambda:entry.load_freeze(args.root,bad),'qualification_materials_changed')
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        assert runtime.snapshot(original)==before
    result={'status':'PASS_ORIGINAL_LEDGER_COPY_ONLY','model_api_calls':0,'original_unchanged':True,
        'original_fingerprint':before['ledger_fingerprint'],'prepared':prepared,'reopened':reopened,
        'future':future,'accounted_micros':state['accounted_micros'],'worst_total_micros':40706380,
        'history_chain':history,'new_plan_sha256':plan_after,'semantic_pass':False,
        'old_semantic_reports':reviews,'early_full_rejected':early_full,'changed_case_rejected':changed_case,
        'historical_contexts_readonly':12,'historical_journals_unchanged':True,
        'actual_entry_initial_projections':projections,
        'frozen_business_implementation_unchanged':True,'authorized_plumbing_changes':sorted(changed),
        'case_sha256':hashlib.sha256(entry.read_bytes(args.qualification/'case.json')).hexdigest()}
    entry.write_new(args.output/'receipt.json',result)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    def deny(*a,**k):raise AssertionError('offline_network_forbidden')
    with patch.object(socket.socket,'connect',deny),patch.object(entry.HTTPSJSONTransport,'post',deny):main()
