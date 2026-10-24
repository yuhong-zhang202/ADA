"""Capacity evidence uses the real graph, never a provider or acceptance oracle."""
import json
import socket
import sqlite3
import sys

import pytest

from ada.adapters.catalog import CatalogSource, digest
from scripts import rag_pilot_preflight as pilot
from testbed.manufacturing.prepare import prepare


@pytest.fixture
def environment(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('offline pilot attempted network access')
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    path = tmp_path / 'environment'
    prepare(path)
    return path


def test_two_arms_preserve_complete_rules_and_finish_prefix(environment):
    source = CatalogSource(environment)
    sliced = pilot.RequirementSlice(source)
    assert sliced.specification['clauses'] == [source.specification['clauses'][0]]
    assert sliced.specification['confirmed_business_reference'] == source.rules
    for arm, calls in [('control', 3), ('enhanced', 6)]:
        result = pilot.probe_arm(environment, arm, count=8, input_cap=43008)
        assert result['complete_requirement_prefix'], result
        assert result['requests'] == calls
        assert result['runtime_api_calls'] == result['raw_record_calls'] == 0
        assert result['semantic_quality'] == 'NOT_TESTED'
        assert all(c['business_reference_sha256'] == digest(source.rules) for c in result['calls'])
        assert all(not g['cloud_roles'] for g in result['persisted_grants_cloud_default']['documents'].values())
    source.check_unchanged()


@pytest.mark.parametrize('arm', ['control', 'enhanced'])
def test_affordable_but_too_small_envelope_stops_without_truncation(environment, arm):
    result = pilot.probe_arm(environment, arm, count=8, input_cap=24576)
    assert not result['complete_requirement_prefix']
    assert 'input_projection_too_large' in result['stop_reason']
    assert result['runtime_api_calls'] == 0


def fake_ledger(path):
    with sqlite3.connect(path) as db:
        db.executescript('CREATE TABLE runs (id TEXT); INSERT INTO runs VALUES ("old");'
                        'CREATE TABLE requests (status TEXT, actual_cost INTEGER, reserve_cost INTEGER);'
                        'INSERT INTO requests VALUES ("SETTLED",14373486,20000000);'
                        'INSERT INTO requests VALUES ("UNKNOWN",NULL,303264);')
        db.execute('CREATE TABLE plan (singleton INTEGER PRIMARY KEY, body TEXT)')
        db.execute('INSERT INTO plan VALUES (1,?)',(json.dumps({'limits':{'stage':{'cost_micros':20000000}}}),))


def test_snapshot_reads_recorded_cap_instead_of_assuming_twenty_yuan(tmp_path):
    ledger=tmp_path/'ledger.sqlite';fake_ledger(ledger)
    with sqlite3.connect(ledger) as db:
        db.execute('UPDATE plan SET body=?',(json.dumps({'limits':{'stage':{'cost_micros':22000000}}}),))
    s=pilot.ledger_snapshot(ledger)
    assert s['recorded_stage_cap_micros']==22000000 and s['balance_micros']==7323250


def test_unknown_overage_uses_each_requests_larger_obligation(tmp_path):
    ledger = tmp_path / 'ledger.sqlite'
    fake_ledger(ledger)
    with sqlite3.connect(ledger) as db:
        db.execute('DELETE FROM requests')
        db.executemany('INSERT INTO requests VALUES (?,?,?)', [
            ('UNKNOWN', 200, 100), ('UNKNOWN', None, 300),
            ('SETTLED', 10, 90), ('PENDING', None, 50)])
    before = ledger.read_bytes()
    snapshot = pilot.ledger_snapshot(ledger)
    assert snapshot['occupied_micros'] == 560
    assert snapshot['balance_micros'] == 20000000 - 560
    assert ledger.read_bytes() == before


def test_cli_preserves_original_ledger_and_reports_full_reservations(environment, tmp_path, monkeypatch):
    ledger = tmp_path / 'accounting' / 'ledger.sqlite'
    ledger.parent.mkdir()
    fake_ledger(ledger)
    before = ledger.read_bytes()
    output = tmp_path / 'reports' / 'probe.json'
    monkeypatch.setattr(sys, 'argv', ['probe', '--environment', str(environment), '--ledger', str(ledger),
                                    '--output', str(output), '--count', '8', '--input-cap', '43008'])
    pilot.main()
    report = json.loads(output.read_text())
    assert ledger.read_bytes() == before
    assert report['ledger']['balance_micros'] == 5323250
    assert report['worst_new_cost_micros'] == 7302312
    assert report['extra_budget_required_micros'] == 1979062
    assert pilot.configuration(43008).output_reservation_tokens == 8202
    with pytest.raises(ValueError, match='unsafe_or_existing_preflight_output'):
        pilot.main()


@pytest.mark.parametrize('destination', ['ledger', 'sibling', 'environment'])
def test_output_cannot_write_into_accounting_or_source(environment, tmp_path, monkeypatch, destination):
    ledger = tmp_path / 'accounting' / 'ledger.sqlite'
    ledger.parent.mkdir()
    fake_ledger(ledger)
    output = {'ledger': ledger, 'sibling': ledger.parent / 'new.json',
              'environment': environment / 'new.json'}[destination]
    monkeypatch.setattr(sys, 'argv', ['probe', '--environment', str(environment), '--ledger', str(ledger),
                                    '--output', str(output)])
    with pytest.raises(ValueError, match='unsafe_or_existing_preflight_output'):
        pilot.main()
