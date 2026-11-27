"""Exercise the real qualification budget, input scope, settlement and resume on a private ledger copy."""
import json, os, shutil, socket, sqlite3, sys, tempfile
from pathlib import Path
from contextlib import closing, ExitStack
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest, canonical
from ada.state import plan_link_window as w, priority_delivery_runtime as runtime, priority_delivery_budget as policy
from ada.state import incremental_window
from ada.state.control import Reservation
from ada.state.readiness_store import ReadinessStore
from ada.agent.readiness import context
from ada.state import reference_delivery, relation_reasoning
from docs.audits.gate_a_source_edges_window_copy import denied
from scripts.mapping_history_compatibility import table_hashes

def fail(*args, **kwargs):
    raise AssertionError('network_disabled_copy')
if not __debug__:
    raise SystemExit('copy audit requires assertions')
root=Path.cwd()
freeze_path=Path(sys.argv[1]).resolve()
dst=Path(sys.argv[2]).resolve()
dst.mkdir(parents=True, mode=0o700,exist_ok=True)
trial=Path(tempfile.mkdtemp(prefix='ledger-copy-',dir=dst))
stage=trial/'stage';stage.mkdir();runs=trial/'runs'
original=runtime.SELECTION_LEDGER_PATH.parent
with closing(entry.ReadOnlyLedger(original)) as ledger:
    before=runtime.snapshot(ledger)
    with closing(sqlite3.connect(stage/'gate-a-issue30.sqlite')) as backup:ledger.db.backup(backup)
shutil.copytree(runtime.SELECTION_RUNS_DIRECTORY,runs)
frozen=entry.load_freeze(root,freeze_path)
w=incremental_window.latest(frozen)
review=dict(code_sha256=digest(frozen['code']),reviewed_commit='a'*40,review_rollout_sha256='b'*64,paid_execution=False)
credential=entry.configuration(policy.QUALIFICATION).credential_ref[4:]
with ExitStack() as stack:
    for guard in (patch.object(socket.socket,'connect',fail),patch.object(entry.HTTPSJSONTransport,'post',fail),
                  patch.object(runtime,'SELECTION_LEDGER_PATH',stage/'gate-a-issue30.sqlite'),patch.object(runtime,'SELECTION_RUNS_DIRECTORY',runs),
                  patch.object(entry,'require_selection_review',return_value=review),patch.object(runtime,'require_selection_execution'),
                  patch.dict(os.environ,{credential:'SOFTWARE_COPY_ONLY'})):
        stack.enter_context(guard)
    with entry.session(root,stage,freeze_path,runs,execute=True,mutate=True,run_unit=policy.QUALIFICATION) as (ledger,frozen,contexts):
        plan,records,state=runtime._checked(ledger)
        future=policy.future_reservation(plan,records)
        assert len(contexts)==len(w.PINS) and runtime.snapshot(ledger)['requests']==w.BASELINE['requests']
        assert ledger.plan['limits']['stage']=={k:w.POLICY['max_stage_'+suffix] for k,suffix in
            (('calls','requests'),('input_tokens','input_tokens'),('output_tokens','output_tokens'),('cost_micros','cost_micros'))}
        assert state['accounted_micros']==w.BASELINE['occupied_micros'] and future['protected_requests']==(7 if w is incremental_window else 46)
        assert state['accounted_micros']+future['protected_micros']==(25761156 if w is incremental_window else 40866436),(state['accounted_micros'],future)
        historic={key:table_hashes(c['store'].connection) for key,c in contexts.items()}
        assert all(c['store'].connection.execute('pragma query_only').fetchone()[0] for c in contexts.values())
        full=denied(lambda:policy._prerequisites(policy.FULL,state,{'qualification':'a'*64},plan),'plan_link_qualification_only')
        budget=denied(lambda:policy.check_affordability(state['accounted_micros'],w.POLICY['max_stage_cost_micros']+1-state['accounted_micros']-future['protected_micros'],future['protected_micros'],plan),'unfunded')
        unknown=denied(lambda:policy.check_unknowns([*runtime.unknowns(ledger),{'id':'copy-only-new-unknown'}]),'new_or_changed_unknown')
        history=runtime.verify_history(ledger)
        attempt = w.FAILED_QUALIFICATION + (':ada:3' if w is incremental_window else ':ada:1')
        sealed=denied(lambda:runtime.request_config(ledger,w.FAILED_QUALIFICATION,attempt),'historical_run_sealed')
        source,knowledge,case=entry.materials(frozen,policy.QUALIFICATION)
        manifest=entry.manifest_for(ledger,frozen,policy.QUALIFICATION,source,knowledge,case)
        s={'manifest':manifest,'source_version':source.version,'phase':'requirement_analysis','requirements':[],
           'evidence':[],'model_calls':0,'tool_calls':0,'discovered':False,'gate_denials':0,'alignments':0,'pending_effect':False,'done':False}
        reference_delivery.initialize(s,knowledge);relation_reasoning.initialize(s)
        adapter=entry.ReadinessModel(entry.configuration(policy.QUALIFICATION),entry.HTTPSJSONTransport())
        adapter.interface_version='thin-contract-v1'
        adapter.bind_audit_policy(manifest['audit_policy']);adapter.bind_mapping_policy(manifest['mapping_policy'])
        adapter.bind_reference_policy(manifest['reference_policy']);adapter.bind_knowledge(knowledge)
        adapter.bind_thin_request('offline-projection:ada:0')
        payload=adapter.project(context(source,s));projection=digest(payload)
        for forbidden in ('host-rubric','NOT_MET','priority_authorization','historical_tables','old_freeze'):
            assert forbidden.encode() not in canonical(payload)
        with closing(ReadinessStore(runs)) as store:
            run=store.run_id
            ledger.register_run(run,manifest,store=store)
            entry.bind_context(ledger,frozen,store,policy.QUALIFICATION)
            rid=run+':ada:0'
            assert runtime.request_config(ledger,run,rid)['max_input_tokens']==20000
            reservation=Reservation(**policy.amount(20000))
            with ledger.sender_guard():
                assert ledger.reserve(rid,run,'requirements','ada',projection,reservation) is None
                assert ledger.settle(rid,{'input_tokens':10,'output_tokens':20},180,'SOFTWARE_COPY_ONLY')
            usage=ledger.usage()
    with entry.session(root,stage,freeze_path,runs,execute=True,mutate=True,run_unit=policy.QUALIFICATION,resume=True) as (ledger,_,contexts):
        assert contexts[policy.QUALIFICATION]['store'].run_id==run
        with ledger.sender_guard():
            reused=ledger.reserve(rid,run,'requirements','ada',projection,reservation)
        assert reused['status']=='SETTLED' and reused['response']=='SOFTWARE_COPY_ONLY' and ledger.usage()==usage
        assert history==runtime.verify_history(ledger)
        assert historic=={k:table_hashes(contexts[k]['store'].connection) for k in historic}
with closing(entry.ReadOnlyLedger(original)) as origin:
    assert runtime.snapshot(origin)==before
out=dict(status='PASS_SOFTWARE_LEDGER_COPY_ONLY',model_api_calls=0,freeze_sha256=digest(frozen),code_sha256=digest(frozen['code']),
         original_unchanged=True,settled_reused=True,full_stopped=True,new_unknown_stopped=True,history_sealed=True,budget_rejected=True,
         historical_journals=len(historic),original_fingerprint=before['ledger_fingerprint'],original_usage=w.BASELINE,
         after_simulated_request=usage,paid_execution=False,copy_only_review_attestation=True,projection_sha256=projection,
         actual_stop_reasons=dict(full=full,budget=budget,unknown=unknown,retired=sealed),protected_future=future)
entry.write_new(dst/'copy.json',out)
print(out['status'],out['freeze_sha256'])
