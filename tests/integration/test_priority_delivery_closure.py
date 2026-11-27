"""Explicit scripted models/reviews prove wiring only, never Gate A semantics."""
import pytest
from scripts.priority_delivery_offline_probe import probe,LABEL


def test_real_catalog_thin_ledger_same_run_to_external_artifact_acceptance(tmp_path):
    receipt=probe(tmp_path/'probe')
    assert receipt['label']==LABEL and receipt['real_business_acceptance'] is False
    assert receipt['api_calls']==0 and receipt['source_type']=='CatalogSource'
    assert receipt['specification_clauses']==8 and receipt['owner_responses']==1
    assert receipt['ledger_requests']==receipt['fake_transport_calls']==receipt['ada_proposals']+1
    assert receipt['tool_executions']==receipt['ada_proposals']+2
    assert receipt['external_data_checks']['passed'] and receipt['original_source_unchanged']


def test_counter_rollback_rejected_before_sandbox(tmp_path):
    with pytest.raises(ValueError,match='tool_calls_changed'):
        probe(tmp_path/'probe',failure='counter_rollback')
    assert not (tmp_path/'probe'/'artifact').exists()


def test_sandbox_failure_retained_without_retry(tmp_path):
    receipt=probe(tmp_path/'probe',failure='sandbox')
    assert receipt['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM'
    assert receipt['artifact'] is None and receipt['external_data_checks'] is None
    assert receipt['tool_executions']==receipt['ada_proposals']+1


def test_changed_owner_approval_never_produces_artifact(tmp_path):
    receipt=probe(tmp_path/'probe',failure='approval_changed')
    assert receipt['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM' and receipt['artifact'] is None
    assert not (tmp_path/'probe'/'artifact').exists()


def test_actual_artifact_change_invalidates_resume_without_new_model(tmp_path):
    receipt=probe(tmp_path/'probe',failure='artifact_tamper')
    assert receipt['stop_reason']=='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
    assert receipt['external_data_checks'] is None or not receipt['external_data_checks']['passed']
