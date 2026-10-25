"""Ledger-backed usage replay: temporary stores and injected transport only."""
import copy
import json

import pytest

from ada.adapters.catalog import digest
from ada.agent.readiness import run
from ada.state import gate_a_delivery as delivery
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_thin_delivery_ledger import accounted
from tests.integration.test_thin_contract_runtime import setup as corrected_setup, Crash


@pytest.mark.parametrize('corrected', [False, True])
@pytest.mark.parametrize('field', ['request_id', 'input_tokens', 'output_tokens', 'estimated_cost_micros', 'raw_wire_sha256',
                                  'host_action_sha256', 'response_sha256', 'projection_sha256',
                                  'thin_binding', 'primary_request_id', 'contract_repair'])
def test_changed_usage_content_same_event_id_cannot_freeze(case, monkeypatch, corrected, field):
    ledger, transport = corrected_setup(case, monkeypatch) if corrected else accounted(case, monkeypatch)
    try:
        result = run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=11)
        assert result['stop_reason'] == 'PAUSED_CHECKPOINT'
        assert not case.store.load().get('delivery_snapshot')
        response = next(e['payload'] for e in case.store.events() if e['kind']=='model_response')
        event = next(e for e in case.store.events() if e['id']==response['usage_event_id'])
        value = copy.deepcopy(event['payload'])
        if field == 'input_tokens': value[field] += 100
        elif field == 'estimated_cost_micros': value[field] += 1
        elif field == 'output_tokens': value[field] = True
        elif field == 'thin_binding': value[field] = {'version':'forged'}
        elif field == 'contract_repair': value[field] = {'repair_request_id':'forged'}
        else: value[field] = '0'*64
        case.store.connection.execute('UPDATE events SET payload=? WHERE id=?', (json.dumps(value), event['id']))
        case.store.connection.commit()
        original_rows = digest(ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall())
        calls = transport.calls
        with pytest.raises(ValueError, match='delivery_'):
            run(case.source, case.model, case.tools, case.store, case.manifest)
        assert not case.store.load().get('delivery_snapshot')
        assert not [e for e in case.store.events() if e['kind']=='delivery_candidate_frozen']
        assert transport.calls == calls
        assert digest(ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()) == original_rows
    finally:ledger.close()


@pytest.mark.parametrize('corrected,recover', [(False,False),(True,False),(True,True)])
def test_normal_corrected_and_recovered_usage_matches_original_rows(case, monkeypatch, corrected, recover):
    ledger, transport = corrected_setup(case, monkeypatch) if corrected else accounted(case, monkeypatch)
    try:
        if recover:
            original_settle = ledger.settle
            def crash_settle(rid, *args):
                result = original_settle(rid, *args)
                if rid.endswith(':contract:1'): raise Crash()
                return result
            monkeypatch.setattr(ledger, 'settle', crash_settle)
            with pytest.raises(Crash):run(case.source,case.model,case.tools,case.store,case.manifest)
            monkeypatch.setattr(ledger, 'settle', original_settle)
        assert run(case.source,case.model,case.tools,case.store,case.manifest)['stop_reason'] == delivery.WAITING
        events = {e['id']:e for e in case.store.events()}
        for response in (e['payload'] for e in events.values() if e['kind']=='model_response'):
            original = case.model.original_request_reader(response['request_id'], response['envelope'])
            usage = events[response['usage_event_id']]['payload']
            assert usage == delivery.canonical_settled_usage(original)
        calls = transport.calls
        delivery.verify(case.source,case.store.load(),case.store,case.knowledge,case.model.original_request_reader)
        assert transport.calls == calls == (12 if corrected else 11)
    finally:ledger.close()


@pytest.mark.parametrize('corrected', [False, True])
@pytest.mark.parametrize('orphan', ['matching_replay', 'changed_replay', 'unknown_request', 'changed_unapplied_response'])
def test_interrupted_usage_without_action_needs_original_request_evidence(case, monkeypatch, corrected, orphan):
    ledger, transport = corrected_setup(case, monkeypatch) if corrected else accounted(case, monkeypatch)
    try:
        assert run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=11)['stop_reason']=='PAUSED_CHECKPOINT'
        response=next(e['payload'] for e in case.store.events() if e['kind']=='model_response')
        usage=copy.deepcopy(next(e['payload'] for e in case.store.events() if e['id']==response['usage_event_id']))
        if orphan in {'changed_replay','changed_unapplied_response'}: usage['input_tokens']+=1
        elif orphan=='unknown_request':usage['request_id']='unsettled-request'
        uid=case.store.append(delivery.Identity(),'model_usage',usage)
        if orphan=='changed_unapplied_response':
            case.store.append(delivery.Identity(),'model_response',dict(response,usage_event_id=uid))
        calls=transport.calls
        if orphan=='matching_replay':
            assert run(case.source,case.model,case.tools,case.store,case.manifest)['stop_reason']==delivery.WAITING
        else:
            with pytest.raises(ValueError,match='delivery_'):
                run(case.source,case.model,case.tools,case.store,case.manifest)
            assert not case.store.load().get('delivery_snapshot')
        assert transport.calls==calls
    finally:ledger.close()
