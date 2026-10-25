"""Read-only correction provenance using temporary SQLite and fake transport."""
import copy
import sqlite3

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.readiness_model import StageAccountedModel
from ada.state.stage import StageLedger
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_priority_thin_runtime import (
    test_real_v30_parent_cap_child_claim_and_frozen_replay as _settled_correction,
)
from tests.unit.test_priority_delivery_runtime import seeded
from tests.unit.test_priority_entry import frozen


def forbidden(*args, **kwargs):
    raise AssertionError('read-only provenance must not create, reserve or send')


def test_readonly_ledger_replays_settled_child_without_writers(case, seeded, monkeypatch):
    _settled_correction(case, seeded, monkeypatch, False)
    ledger = seeded[0]
    response = next(e['payload'] for e in case.store.events() if e['kind'] == 'model_response')
    child_id = response['request_id']
    assert child_id.endswith(':contract:1')
    before_ledger = list(ledger.db.iterdump())
    before_events = copy.deepcopy(case.store.events())
    before_checkpoint = copy.deepcopy(case.store.load())
    monkeypatch.setattr(StageLedger, '__init__', forbidden)
    monkeypatch.setattr(entry.ReadOnlyLedger, 'sender_guard', forbidden)
    monkeypatch.setattr(entry.ReadOnlyLedger, 'reserve', forbidden)
    monkeypatch.setattr(case.model.model.transport, 'post', forbidden)
    readonly = entry.ReadOnlyLedger(ledger.directory)
    try:
        assert isinstance(readonly, StageLedger)
        assert readonly.db.execute('PRAGMA query_only').fetchone()[0] == 1
        model = StageAccountedModel(case.model.model, readonly, case.store.run_id, forbidden)
        model.bind_repair_store(case.store)
        original = model.original_request_reader(child_id, response['envelope'])
        assert original['response'] == ledger.request(child_id)['response']
        assert original['host_interpretation']['thin_binding'] == response['thin_binding']
        assert original['host_interpretation']['contract_repair']['formal_acceptance'] is False
        assert list(ledger.db.iterdump()) == before_ledger
        assert case.store.events() == before_events
        assert case.store.load() == before_checkpoint
    finally:
        readonly.close()


@pytest.mark.parametrize('query_only', [True, False])
def test_readonly_ledger_sqlite_denies_dml_and_ddl_even_without_query_only(seeded, monkeypatch, query_only):
    ledger = seeded[0]
    before = list(ledger.db.iterdump())
    monkeypatch.setattr(StageLedger, '__init__', forbidden)
    readonly = entry.ReadOnlyLedger(ledger.directory)
    try:
        if not query_only:
            readonly.db.execute('PRAGMA query_only=OFF')
        for statement in ('UPDATE plan SET body=body', 'CREATE TABLE forbidden_write(value TEXT)'):
            with pytest.raises(sqlite3.OperationalError, match='readonly'):
                readonly.db.execute(statement)
            readonly.db.rollback()
        assert list(ledger.db.iterdump()) == before
    finally:
        readonly.close()


def test_readonly_preflight_never_uses_inherited_mutation_or_sender(frozen, monkeypatch, tmp_path):
    ledger, path, _, _ = frozen
    before = list(ledger.db.iterdump())
    monkeypatch.setattr(StageLedger, '__init__', forbidden)
    for name in ('sender_guard', 'reserve', 'settle', 'unknown', 'amend_plan', 'register_run'):
        monkeypatch.setattr(entry.ReadOnlyLedger, name, forbidden)
    monkeypatch.setattr(entry, 'HTTPSJSONTransport', forbidden)
    monkeypatch.setattr(entry, 'ReadinessStore', forbidden)
    result = entry.preflight(tmp_path, ledger.directory, path)
    assert result['model_api_calls'] == 0
    assert result['paid_enabled'] is False and result['gate_a_pass'] is False
    assert list(ledger.db.iterdump()) == before
    assert not (ledger.directory / 'sender.lock').exists()
