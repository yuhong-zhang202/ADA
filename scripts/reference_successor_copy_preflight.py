"""Offline migration rehearsal on copies; originals remain read-only.

No transport or secret is used. This tests accounting/history admission, not
model quality. Only the copied plan and its amendment history may change.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import socket
import sqlite3

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import reference_successor_bridge as bridge
from ada.state import priority_delivery_runtime as runtime
from scripts.mapping_history_compatibility import file_hashes, table_hashes


def rehearse(root, stage, runs, previous_freeze, output):
    output.mkdir(parents=True, exist_ok=False)
    before_code = digest(entry.implementation(root))
    originals = file_hashes(stage, runs, previous_freeze)
    copied_stage = output / 'stage'; copied_stage.mkdir()
    copied_runs = output / 'runs'; copied_runs.mkdir()
    original = entry.ReadOnlyLedger(stage)
    try:
        before = table_hashes(original.db)
        snapshot = runtime.snapshot(original)
        target = sqlite3.connect(copied_stage / 'gate-a-issue30.sqlite')
        try: original.db.backup(target)
        finally: target.close()
    finally: original.close()
    for run_id in bridge.PINS:
        shutil.copytree(runs / run_id, copied_runs / run_id, symlinks=False)
    copied_freeze = output / 'previous-freeze.json'
    copied_freeze.write_bytes(entry.read_bytes(previous_freeze, 4194304))
    new_freeze = output / 'freeze.json'
    copied_files = file_hashes(copied_stage, copied_runs, copied_freeze)
    saved_connect = socket.socket.connect
    def denied(*args, **kwargs):
        raise AssertionError('offline_migration_network_forbidden')
    socket.socket.connect = denied
    try:
        prepared = entry.prepare_reference_successor(root, copied_stage, new_freeze,
                                                   copied_freeze, copied_runs)
        checked_before = entry.preflight(root, copied_stage, new_freeze, copied_runs)
        with entry.session(root, copied_stage, new_freeze, copied_runs,
                           execute=True, mutate=True) as (ledger, freeze, contexts):
            migrated = runtime.snapshot(ledger)
            changed = table_hashes(ledger.db)
            receipt_hash = digest(ledger._reference_successor_bridge)
            assert len(contexts) == 10
            assert all(c['store'].connection.execute('PRAGMA query_only').fetchone()[0] == 1
                       for c in contexts.values())
            assert ledger.plan['limits']['stage']['calls'] == 455
            assert ledger.plan['max_runs'] == 60
            assert ledger.plan['limits']['stage']['cost_micros'] == 40000000
        checked_after = entry.preflight(root, copied_stage, new_freeze, copied_runs)
        with entry.session(root, copied_stage, new_freeze, copied_runs,
                           execute=True, mutate=True) as (ledger, _, _):
            assert table_hashes(ledger.db) == changed, 'reopen_must_not_repeat_amendment'
            assert digest(ledger._reference_successor_bridge) == receipt_hash
        for field in ('requests', 'runs', 'occupied_micros', 'input_tokens', 'output_tokens', 'unknowns'):
            assert snapshot[field] == migrated[field], field
        changed_tables = [name for name in before if before[name] != changed[name]]
        assert set(changed_tables) == {'plan', 'plan_amendments'}, changed_tables
        after_copy_files = file_hashes(copied_stage, copied_runs, copied_freeze)
        for path, value in copied_files.items():
            if str(copied_stage) not in path:
                assert after_copy_files[path] == value, 'copied_historical_journal_changed'
        original = entry.ReadOnlyLedger(stage)
        try:
            assert table_hashes(original.db) == before
            assert runtime.snapshot(original) == snapshot
        finally: original.close()
        assert file_hashes(stage, runs, previous_freeze) == originals
        assert digest(entry.implementation(root)) == before_code, 'implementation_changed_during_rehearsal'
        report = {'version': 'reference-successor-copy-preflight-v1',
            'time_utc': datetime.now(timezone.utc).isoformat(), 'status': 'PASS',
            'model_api_calls': 0, 'gate_a_pass': False,
            'implementation_sha256': before_code,
            'script_sha256': sha256(Path(__file__).read_bytes()).hexdigest(),
            'original_tables_unchanged': True, 'original_files_unchanged': True,
            'historical_copied_journals_unchanged': True, 'reopen_amendment_idempotent': True,
            'copied_changed_tables': changed_tables, 'old_unknown_reservations_preserved': True,
            'history_run_count': 10, 'bridge_sha256': receipt_hash,
            'prepare': prepared, 'readonly_before': checked_before, 'readonly_after': checked_after,
            'stage': {k: snapshot[k] for k in ('requests','runs','occupied_micros','input_tokens','output_tokens')},
            'new_limits': {'calls': 455, 'runs': 60, 'cost_micros': 40000000}}
        entry.write_new(output / 'receipt.json', report)
        return report
    finally:
        socket.socket.connect = saved_connect


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'stage', 'runs', 'previous-freeze', 'output'):
        p.add_argument('--' + name, type=Path, required=True)
    a = p.parse_args()
    result = rehearse(a.root, a.stage, a.runs, a.previous_freeze, a.output)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
