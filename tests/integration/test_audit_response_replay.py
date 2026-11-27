"""Audit metadata must be reconstructed, not merely copied from event labels."""
import copy
import json
import pytest
from ada.agent.readiness import run
from ada.domain.action_audit import SEPARATED
from ada.state import gate_a_delivery as delivery
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_thin_delivery_ledger import accounted


@pytest.mark.parametrize('field', ['audit_policy', 'audit_warnings'])
def test_altered_response_audit_event_is_rejected_without_transport(case, monkeypatch, field):
    case.manifest['audit_policy'] = SEPARATED
    ledger, transport = accounted(case, monkeypatch)
    case.model.model.bind_audit_policy(SEPARATED)
    original = transport.post
    def post(config, payload):
        result = original(config, payload)
        value = json.loads(result['choices'][0]['message']['content'])
        value['reason'] = 'Neutral retained audit text. ' * 30
        result['choices'][0]['message']['content'] = json.dumps(value)
        return result
    transport.post = post
    try:
        result = run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=1)
        assert result['stop_reason'] == 'PAUSED_CHECKPOINT'
        events = copy.deepcopy(case.store.events())
        event = next(e for e in events if e['kind'] == 'model_response')
        event['payload'].pop(field)
        before = transport.calls
        with pytest.raises(ValueError, match='delivery_response_audit_metadata_changed'):
            delivery._replay(case.source, case.store.load(), events,
                             case.model.original_request_reader, require_complete=False)
        assert transport.calls == before
    finally:
        ledger.close()
