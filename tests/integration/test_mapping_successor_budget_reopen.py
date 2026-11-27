"""Reopen/copy integration using synthetic ledger history, with no transport.

This file proves budget persistence and replay boundaries, not semantic quality;
production compatibility receipts are exercised by separate bridge/copy tests.
"""
import copy
import hashlib
import shutil

import pytest

from ada.cli_gate_a_priority import ReadOnlyLedger
from ada.state import priority_delivery_budget as p
from ada.state import priority_delivery_runtime as r
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from tests.unit.test_priority_delivery_runtime import seeded, reserve
from tests.unit.test_bound_reference_budget import amended
from tests.unit.test_audit_successor_budget import successor_ready
from tests.unit.test_mapping_successor_budget import mapping_ready, activate, new_manifest, RETIRED


def fixture_bindings(original,reopened):
    # Explicit test-only verifier bindings. Real bind validates source/journals.
    for key in ('_test_audit_bridge','_test_mapping_bridge','_test_admission_packets'):
        setattr(reopened,key,copy.deepcopy(getattr(original,key)))
    reopened._priority_run_stores=dict(original._priority_run_stores)


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_synthetic_copy_reopens_history_without_new_requests_or_releasing_slots(mapping_ready,tmp_path):
    ledger=activate(mapping_ready)
    original_path=ledger.directory/'gate-a-issue30.sqlite'
    original_hash=file_hash(original_path)
    destination=tmp_path/'copy';destination.mkdir()
    copy_path=destination/original_path.name;shutil.copyfile(original_path,copy_path)
    copied_hash=file_hash(copy_path)
    reader=ReadOnlyLedger(destination)
    try:
        fixture_bindings(ledger,reader)
        plan,records,state=r._checked(reader)
        assert state['accounted_micros']==22579296
        assert len(records)==9 and len(r.active_records(reader))==7
        assert p.future_reservation(plan,records)['protected_requests']==44
        for run_id,index,cap in ((RETIRED,0,20000),(RETIRED,1,100000),
                (p.AUDIT_SUCCESSOR['retired_qualification_run_id'],3,100000)):
            assert r.request_config(reader,run_id,f'{run_id}:ada:{index}')['max_input_tokens']==cap
        assert r.request_config(reader,p.BOUND_PARENT.split(':')[0],p.BOUND_PARENT+':contract:1')['max_input_tokens']==21000
        assert reader.usage()==(407,2200092,1223886,22579296)
    finally:reader.close()
    assert file_hash(copy_path)==copied_hash and file_hash(original_path)==original_hash
    writer=StageLedger(destination,copy.deepcopy(ledger.plan))
    try:
        fixture_bindings(ledger,writer)
        before=list(writer.db.iterdump())
        for index in range(2):
            assert reserve(writer,RETIRED,f'{RETIRED}:ada:{index}')['status']=='SETTLED'
        for suffix in (':ada:2',':ada:1:contract:1'):
            with pytest.raises(ValueError,match='historical_run_sealed'):
                reserve(writer,RETIRED,RETIRED+suffix)
        assert list(writer.db.iterdump())==before
    finally:writer.close()
    assert file_hash(copy_path)==copied_hash and file_hash(original_path)==original_hash


def test_writer_reopen_replays_settled_slot_and_terminal_state_closes_unused_slots(mapping_ready,tmp_path):
    ledger=activate(mapping_ready);ledger.register_run('new-q',new_manifest(ledger))
    reserve(ledger,'new-q','new-q:ada:0')
    ledger.settle('new-q:ada:0',{'input_tokens':100,'output_tokens':50},600,'{}')
    writer=StageLedger(ledger.directory,copy.deepcopy(ledger.plan))
    store=ReadinessStore(tmp_path/'qualification-journal');store.run_id='new-q'
    try:
        fixture_bindings(ledger,writer)
        before=list(writer.db.iterdump())
        assert reserve(writer,'new-q','new-q:ada:0')['status']=='SETTLED'
        assert list(writer.db.iterdump())==before
        # No model is called; this is an ordinary synthetic reservation/settlement.
        reserve(writer,'new-q','new-q:ada:1')
        writer.settle('new-q:ada:1',{'input_tokens':100,'output_tokens':50},600,'{}')
        assert writer.usage()[0]==409
        store.save({'done':True,'stop_reason':'INCOMPLETE_MODEL_nonrepairable_contract_error'})
        r.bind_run_store(writer,store);before=list(writer.db.iterdump())
        for suffix in (':ada:2',':ada:1:contract:1'):
            with pytest.raises(ValueError,match='terminal_run_sealed'):
                reserve(writer,'new-q','new-q'+suffix)
        assert list(writer.db.iterdump())==before
        assert r.verify_history(writer)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
    finally:store.close();writer.close()


def test_missing_rebound_mapping_bridge_rejects_new_register_without_writes(mapping_ready):
    ledger=activate(mapping_ready)
    reader=StageLedger(ledger.directory,copy.deepcopy(ledger.plan))
    try:
        fixture_bindings(ledger,reader);del reader._test_mapping_bridge
        before=list(reader.db.iterdump())
        with pytest.raises(ValueError,match='host_binding_required'):
            reader.register_run('new-q',new_manifest(reader))
        assert list(reader.db.iterdump())==before
    finally:reader.close()
