"""Exercise the paid entry on a SQLite backup with network completely disabled."""
import json
import os
import socket
import sqlite3
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from ada.adapters import relation_representation as wire
from ada.adapters.catalog import digest
from ada.state import short_trial_budget as budget, priority_delivery_runtime as runtime
from ada.state.control import Reservation
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from docs.audits.gate_a_short_links_offline import SoftwareReplies, blocked
from scripts import run_short_link_diagnostic as paid, short_link_diagnostic as trial


def rejected(operation):
    try:
        operation()
    except (ValueError,PermissionError) as exc:
        return str(exc)
    raise AssertionError('unexpected_permission')


def replay(*, rejected_correction=False):
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        directory=Path(tmp); stage=directory/'stage';stage.mkdir()
        origin=runtime.SELECTION_LEDGER_PATH.parent
        ro=stack.enter_context(closing(paid.entry.ReadOnlyLedger(origin)))
        before=runtime.snapshot(ro)
        db=stage/'gate-a-issue30.sqlite'
        with closing(sqlite3.connect(db)) as backup:
            ro.db.backup(backup)
        source,knowledge=trial.materials(paid.review.DIRECTORY)
        review={'reviewed_commit':'a'*40,'base':budget.BASE,'review_session':'copy-only','review_rollout_sha256':'b'*64}
        fake=SoftwareReplies(source, omit_link=rejected_correction)
        original_adapter=trial.adapter
        def adapter(k,state,cap,transport):
            m=original_adapter(k,state,cap,transport)
            if transport is fake:
                fake.model=m
            return m
        initial_post=fake.post
        def post(config,payload):
            rid=fake.model._thin_request_id
            if not rid.endswith(':contract:1'):
                fake.envelopes[rid]=wire.restore_context(json.loads(payload['messages'][-1]['content']))
            return initial_post(config,payload)
        fake.post=post
        for guard in (patch.object(socket.socket,'connect',blocked),patch.object(paid.entry.HTTPSJSONTransport,'post',blocked),
                      patch.object(paid.review,'verify',return_value=review),patch.object(trial,'adapter',adapter),
                      patch.object(runtime,'SELECTION_LEDGER_PATH',db),patch.object(runtime,'SELECTION_RUNS_DIRECTORY',directory/'runs'),
                      patch.dict(os.environ,{'DASHSCOPE_API_KEY':'SOFTWARE-COPY-ONLY'})):
            stack.enter_context(guard)
        ledger=stack.enter_context(closing(StageLedger(stage,ro.plan)))
        store=stack.enter_context(closing(ReadinessStore(runtime.SELECTION_RUNS_DIRECTORY)))
        auth=paid.Admission(ledger,store,source,knowledge,review)
        ledger._short_trial=auth
        ledger.amend_plan(budget.budget(ro.plan,before,store.run_id,review),review)
        budget.verify_history(ledger)
        state=auth.initial();store.save(state)
        ledger.register_run(store.run_id,state['manifest'],store=store)
        amount=Reservation(**paid.policy.amount(20000))
        with ledger.sender_guard():
            mismatched=rejected(lambda:ledger.reserve(store.run_id+':ada:0',store.run_id,'requirements','ada','c'*64,amount))
        result=paid.execute(ledger,auth,fake)
        assert result['planning']['accepted'] is not rejected_correction and all(d['accepted'] for d in result['drafts'])
        if rejected_correction:
            assert result['planning']['error']=='plan_link_patch_rule_set_changed'
        assert len(fake.calls)==4
        usage=ledger.usage()
        again=paid.execute(ledger,auth,fake)
        assert again==result and len(fake.calls)==4 and ledger.usage()==usage
        fifth=rejected(lambda:budget.request_config(ledger,store.run_id,store.run_id+':ada:3'))
        old=rejected(lambda:budget.request_config(ledger,'1ccb4f65fae94e739f34a195671eb43b','old:ada:3'))
        second=stack.enter_context(closing(ReadinessStore(runtime.SELECTION_RUNS_DIRECTORY)))
        extra=rejected(lambda:ledger.register_run(second.run_id,state['manifest'],store=second))
        # Perturb the copy within a rollback to prove the frozen old rows are checked.
        ledger.db.execute('BEGIN')
        ledger.db.execute("UPDATE requests SET response='software-copy' WHERE rowid=1")
        history=rejected(lambda:budget.verify_history(ledger))
        ledger.db.execute('ROLLBACK')
        budget.verify_history(ledger)
        assert (mismatched,fifth,old,extra,history)==('diagnostic_bounded_projection_required','diagnostic_four_slots_only',
            'diagnostic_historical_run_sealed','stage_run_limit','priority_historical_content_changed')
        assert runtime.snapshot(ro)==before
        return dict(classification='software_copy_only',qwen_calls=0,original_unchanged=True,absolute_run_cap=66,
                    exact_replay_without_resend=True,simulated_correction_accepted=not rejected_correction,source_and_slot_checks=[mismatched,fifth,old,extra,history],
                    max_new_cost_micros=1073536,stage_before={k:before[k] for k in budget.BASELINE},
                    simulated_new_requests=len(fake.calls),original_two_unknowns_retained=True)


if __name__=='__main__':
    print(json.dumps({'accepted':replay(),'rejected':replay(rejected_correction=True)},ensure_ascii=False,indent=2))
