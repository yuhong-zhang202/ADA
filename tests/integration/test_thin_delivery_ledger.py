"""Real graph + thin adapter + temporary ledger; transport/review are test doubles.

No provider/Docker calls, credentials or semantic acceptance evidence.
"""
import copy
from dataclasses import asdict, replace
import json

import pytest

from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.cli_gate_a import PLAN_V22
from ada.state import gate_a_delivery as delivery
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from tests.integration.test_gate_a_delivery import case, register


def accounted(c, monkeypatch):
    monkeypatch.setenv('ADA_THIN_DELIVERY_TEST_KEY', 'FAKE-TEST-ONLY')
    cfg = replace(configuration(190000), credential_ref='env:ADA_THIN_DELIVERY_TEST_KEY')
    ledger = StageLedger(c.root/'temporary-ledger', copy.deepcopy(PLAN_V22))
    c.manifest['model_config'] = json.loads(json.dumps(asdict(cfg)))
    ledger.register_run(c.store.run_id, c.manifest)
    neutral = c.model

    class Transport:
        calls = 0
        def post(self, config, payload):
            self.calls += 1
            adapter = self.adapter
            rid = adapter._thin_request_id
            raw, _ = neutral.propose(self.envelope, rid, 'requirements')
            value = json.loads(raw)
            # The neutral host-only fixture permits [] for discovery; the actual
            # current native schema asks for a known reference when one exists.
            if self.envelope['state']['phase'] == 'discovery':
                value['evidence_ids'] = [self.envelope['state']['known_evidence'][-1]['id']]
            bound = json.loads(adapter._thin_bindings[rid].fields_json)
            for name in bound['action']:
                value.pop(name)
            for name in bound['parameters']:
                value['parameters'].pop(name)
            return {'model': config.model_id, 'usage': {'prompt_tokens': 1, 'completion_tokens': 1},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(value)}}]}

    class CapturingModel(ReadinessModel):
        def project(self, envelope):
            self.transport.envelope = copy.deepcopy(envelope)
            return super().project(envelope)

    transport = Transport()
    adapter = CapturingModel(cfg, transport)
    adapter.interface_version = 'thin-contract-v1'
    transport.adapter = adapter
    c.model = StageAccountedModel(adapter, ledger, c.store.run_id, lambda: None)
    return ledger, transport


def test_thin_original_ledger_handoff_and_zero_send_review_replay(case, monkeypatch):
    ledger, transport = accounted(case, monkeypatch)
    try:
        result = run(case.source, case.model, case.tools, case.store, case.manifest)
        assert result['stop_reason'] == delivery.WAITING
        assert transport.calls == ledger.usage()[0] == 11
        for event in case.store.events():
            if event['kind'] == 'model_response':
                original = ledger.request(event['payload']['request_id'])
                wire = json.loads(original['response'])
                assert 'tool' not in wire and 'evidence_ids' not in wire
                assert event['payload']['raw_is_host_interpretation'] is True
        register(case)
        result = run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=12)
        assert result['stop_reason'] == 'PAUSED_CHECKPOINT'
        assert transport.calls == ledger.usage()[0] == 12
        state = case.store.load()
        assert state['tool_calls'] == state['model_calls'] == 12
        before = digest(ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall())
        delivery.verify(case.source, state, case.store, case.knowledge, case.model.original_request_reader)
        assert transport.calls == 12
        assert before == digest(ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall())
    finally:
        ledger.close()


@pytest.mark.parametrize('tamper', ['raw', 'projection', 'pending'])
def test_handoff_rejects_tampered_actual_ledger_before_any_new_send(case, monkeypatch, tamper):
    ledger, transport = accounted(case, monkeypatch)
    try:
        assert run(case.source, case.model, case.tools, case.store, case.manifest)['stop_reason'] == delivery.WAITING
        rid = case.store.run_id + ':ada:0'
        if tamper == 'raw':
            row = ledger.request(rid); value = json.loads(row['response'])
            value['reason'] = 'Different original response'
            ledger.db.execute('UPDATE requests SET response=? WHERE id=?', (json.dumps(value), rid))
        elif tamper == 'projection':
            ledger.db.execute('UPDATE requests SET projection=? WHERE id=?', ('0'*64, rid))
        else:
            ledger.db.execute("UPDATE requests SET status='PENDING' WHERE id=?", (rid,))
        with pytest.raises(Exception):
            delivery.review_packet(case.source, case.store, case.knowledge, case.model.original_request_reader)
        assert transport.calls == 11
    finally:
        ledger.close()
