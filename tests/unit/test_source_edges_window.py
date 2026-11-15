"""Finite-window bindings; all model/material examples here are software fixtures."""
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from ada import cli_gate_a_priority as entry
from ada.state import priority_delivery_budget as p, priority_delivery_runtime as r


def test_authority_matches_exact_approved_proposal_and_totals():
    auth = r.SOURCE_EDGES_AUTHORIZATION
    root = Path(r.__file__).resolve().parents[3]
    assert hashlib.sha256((root / auth['proposal_path']).read_bytes()).hexdigest() == auth['proposal_sha256']
    assert (auth['max_stage_requests'], auth['max_stage_runs'], auth['max_stage_cost_micros']) == (470, 64, 41000000)
    assert (auth['max_new_requests'], auth['max_new_runs'], auth['extra_restarts'], auth['transport_retries']) == (46, 2, 0, 0)
    policy = {'reference_successor': p.REFERENCE_SUCCESSOR, 'staging_successor': p.STAGING_SUCCESSOR,
              'selection_successor': p.SELECTION_SUCCESSOR, 'source_edges_successor': p.SOURCE_EDGES_SUCCESSOR}
    caps = [cap for unit in (p.QUALIFICATION, p.FULL)
            for cap in (*p._schedule(unit, policy), p.correction_cap(policy))]
    assert len(caps) == 46 and sum(caps) == 6500000
    assert r.SOURCE_EDGES_BASELINE['occupied_micros'] + sum(p.amount(c)['cost_micros'] for c in caps) == 40822016
    assert r.SOURCE_EDGES_BASELINE['input_tokens'] + sum(caps) == auth['max_stage_input_tokens']
    assert r.SOURCE_EDGES_BASELINE['output_tokens'] + len(caps)*p.OUTPUT == auth['max_stage_output_tokens']


def test_empty_new_authority_rejected_before_database_access():
    with pytest.raises(PermissionError, match='source_edges_successor_authorization_changed'):
        r._amend_source_edges_successor(None, {}, None)


def test_previous_launch_review_cannot_authorize_new_window(tmp_path, monkeypatch):
    monkeypatch.setattr(r, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(r, 'SELECTION_LEDGER_PATH', tmp_path/'gate-a-issue30.sqlite')
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {
        'selection_successor': {}, 'source_edges_successor': {}, 'qualification': {}, 'code': {}})
    old = {'version': r.VERSION, 'selection_successor': {'launch_review': {'code_sha256': 'old'}}}
    monkeypatch.setattr(entry, 'ReadOnlyLedger', lambda *args: SimpleNamespace(plan=old, close=lambda: None))
    monkeypatch.setattr(entry, 'StageLedger', lambda *args: pytest.fail('unreviewed new window opened writer'))
    monkeypatch.setenv(entry.configuration(p.QUALIFICATION).credential_ref[4:], 'SOFTWARE_ONLY')
    calls = []
    def missing(root, code, *, source_edges=False):
        calls.append(source_edges)
        raise PermissionError('new_window_review_required')
    monkeypatch.setattr(entry, 'require_selection_review', missing)
    with pytest.raises(PermissionError, match='new_window_review_required'):
        with entry.session(tmp_path, tmp_path, tmp_path, tmp_path, execute=True, mutate=True,
                           run_unit=p.QUALIFICATION):
            pytest.fail('new window opened')
    assert calls == [True]


@pytest.mark.parametrize('field', ['relation_representation', 'normal_source_review', 'relation_reasoning'])
@pytest.mark.parametrize('value', [None, False, 'shared-context-selections-v2'])
def test_new_run_requires_new_contract_not_old_window(field, value):
    plan = {'source_edges_successor': {'bridge': {'preserved_manifests': {}}},
            'selection_successor': {}, 'representation_successor': {'exists': True},
            'staging_successor': {'exists': True}}
    manifest = {k: p.SOURCE_EDGES_SUCCESSOR[k] for k in
                ('relation_reasoning', 'normal_source_review', 'relation_representation')}
    manifest.update(plan=copy.deepcopy(plan), budget_window=p.QUALIFICATION)
    manifest[field] = value
    with pytest.raises(ValueError, match='source_edges_manifest_changed'):
        r._unit(SimpleNamespace(plan=plan), manifest)
