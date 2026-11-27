"""Pure audit guards only; no original ledger, model responses or freeze read."""
import copy

import pytest

from ada.adapters.catalog import digest
from ada.state.priority_delivery_budget import OLD_UNKNOWNS
from docs.audits import gate_a_reference_history as audit


def sample():return dict(audit.EXPECTED,unknowns=copy.deepcopy(list(OLD_UNKNOWNS)))


def test_exact_snapshot_and_two_original_unknowns_are_required():
    audit.validate_snapshot(sample(),{'SETTLED':409,'UNKNOWN':2})


@pytest.mark.parametrize('field',list(audit.EXPECTED))
def test_snapshot_drift_rejects_without_reading_any_ledger(field):
    changed=sample();changed[field]+=1
    with pytest.raises(ValueError,match='actual_stage_snapshot_changed'):
        audit.validate_snapshot(changed,{'SETTLED':409,'UNKNOWN':2})


@pytest.mark.parametrize('statuses',[{'SETTLED':408,'UNKNOWN':2,'PENDING':1},
                                   {'SETTLED':410,'UNKNOWN':1}, {'SETTLED':409}])
def test_pending_or_changed_status_counts_are_rejected(statuses):
    with pytest.raises(ValueError,match='historical_status_changed'):
        audit.validate_snapshot(sample(),statuses)


def test_unknown_reservation_must_not_be_released():
    changed=sample();changed['unknowns'][0]['reserve_cost']=0
    with pytest.raises(ValueError,match='unknown'):
        audit.validate_snapshot(changed,{'SETTLED':409,'UNKNOWN':2})


def test_corrupted_freeze_rejects_against_fixed_hash(monkeypatch):
    frozen={'neutral':'synthetic-only','version':1}
    monkeypatch.setattr(audit,'FREEZE_SHA256',digest(frozen))
    audit.validate_saved_freeze(copy.deepcopy(frozen))
    changed=dict(frozen,version=2)
    with pytest.raises(ValueError,match='published_mapping_freeze_changed'):
        audit.validate_saved_freeze(changed)


def test_receipt_path_cannot_overwrite_prior_evidence(tmp_path):
    output=tmp_path/'receipt.json';output.write_text('prior evidence')
    with pytest.raises(ValueError,match='new_receipt_path_required'):
        audit.check(tmp_path,tmp_path/'unread-stage',tmp_path/'unread-runs',tmp_path/'unread-freeze',output)
    assert output.read_text()=='prior evidence'
