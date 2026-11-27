"""Existing workflow and external artifact checks through the new wire."""
import copy
import json
import pytest

from ada.adapters.relation_representation import KEY, VERSION, SELECTION_VERSION, SOURCE_EDGES_VERSION
from ada.state.priority_delivery_runtime import _unit
from ada.state.gate_a_delivery import _replay
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_mapping_representation_handoff import mapping_case
from tests.integration.test_relation_staging_handoff import build
from tests.integration.test_source_obligations_handoff import source_action


@pytest.mark.parametrize('failure',[None,'counter_rollback','approval_changed','sandbox','artifact_tamper'])
@pytest.mark.parametrize('version',[VERSION,SELECTION_VERSION,SOURCE_EDGES_VERSION])
def test_entire_route_and_external_failures(tmp_path,failure,version):
    from docs.audits.gate_a_source_review_full_route import probe
    if failure=='counter_rollback':
        with pytest.raises(ValueError,match='delivery_checkpoint_tool_calls_changed'):
            probe(tmp_path/'route',failure=failure,representation=version)
        return
    receipt=probe(tmp_path/'route',failure=failure,representation=version)
    assert receipt['api_calls']==0 and receipt['real_business_acceptance'] is False
    assert receipt['fake_transport_calls']==22 and receipt['owner_responses']==1
    if failure is None:assert receipt['external_data_checks']['passed']
    else:assert receipt['stop_reason'] not in {'COMPLETE','REQUIREMENT_ACCEPTANCE_COMPLETE'}


@pytest.mark.parametrize('version',[VERSION,SELECTION_VERSION,SOURCE_EDGES_VERSION])
def test_old_window_rejects_new_policy_before_admission_and_replay_requires_exact_wire(mapping_case,version):
    c=build(mapping_case,normal_source_review='normal-source-review-v1',
            relation_representation=version,transform=source_action)
    before=list(c.ledger.db.iterdump())
    with pytest.raises(ValueError,match='priority_relation_representation_paid_window_not_authorized'):
        _unit(c.ledger,c.manifest,c.case.store.run_id)
    assert list(c.ledger.db.iterdump())==before
    state=c.case.store.load();changed=copy.deepcopy(state)
    changed['manifest'].pop(KEY)
    with pytest.raises((ValueError,RuntimeError)):
        _replay(c.case.source,changed,c.case.store.events(),c.model.original_request_reader)
    first=json.loads(c.transport.raw[0])
    assert 'obligations' in first['parameters'] and 'source_obligations' not in first['parameters']
