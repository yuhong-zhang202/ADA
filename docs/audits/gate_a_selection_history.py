"""Replay historical interfaces and reject v2 on a copy of the spent window.

The historical freeze is read as historical data, not loaded as a current-code
execution freeze. All original stores are query-only. No provider or credentials.
"""
import argparse
import copy
from contextlib import closing
import json
from pathlib import Path
import socket
import sqlite3
from unittest.mock import patch

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.adapters.relation_representation import KEY, SELECTION_VERSION
from ada.agent.readiness import context
from ada.state import gate_a_delivery as delivery, priority_admission as admission
from ada.state import priority_delivery_budget as policy, priority_delivery_runtime as runtime
from ada.state.stage import StageLedger
from scripts.mapping_history_compatibility import table_hashes


def deny(*args, **kwargs):
    raise AssertionError('offline_selection_history_network_forbidden')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('stage', 'runs', 'freeze', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args(); args.output.mkdir()
    frozen = json.loads(args.freeze.read_bytes())
    assert digest(frozen) == 'f91f5f873fd533ee7b43e3bb298a036884023e899adc8c42f0b50f0aab910494'
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        before = runtime.snapshot(original)
        contexts = entry.rebind_runs(original, frozen, args.runs, readonly=True)
        journals = {k: table_hashes(c['store'].connection) for k, c in contexts.items()}
        try:
            history = runtime.verify_history(original); replayed = []
            for c in contexts.values():
                s = c['store'].load()
                if not c.get('case') and s and s.get('relation_plan'):
                    delivery._replay(c['source'], s, c['store'].events(), c['model'].original_request_reader,
                                     require_complete=False)
                    replayed.append({'run_id': c['store'].run_id, 'stop_reason': s.get('stop_reason')})
            retired = contexts[policy.REPRESENTATION_RETIRED_QUALIFICATION]
            decisions = [json.loads(e['payload']['report_text'])['decision'] for e in retired['store'].events()
                         if e['kind'] == 'priority_review_completed']
            assert decisions == ['NOT_MET', 'NOT_MET']
            latest = contexts[policy.QUALIFICATION]; s = latest['store'].load()
            assert latest['store'].run_id == '9b441c6fb78647cab983339c2f8dfa7e'
            rid = latest['store'].run_id+':ada:0'
            saved = latest['model'].original_request_reader(rid, context(latest['source'], s))
            original_refs = json.loads(original.request(rid)['response'])['parameters']['plan']['operations'][0]['clause_refs']
            restored_refs = json.loads(saved['host_interpretation']['raw'])['parameters']['plan']['operations'][0]['clause_refs']
            assert restored_refs == original_refs == ['S1', 'S2', 'S1', 'S2', 'S1', 'S2']
            assert s['stop_reason'] == 'INCOMPLETE_MODEL_nonrepairable_contract_error'
            try:
                admission.qualification_packet(original, read_only=True)
            except ValueError as exc:
                assert str(exc) == 'priority_qualification_candidate_required'
            else:
                raise AssertionError('failed_plan_admitted')
            stage = args.output/'stage'; stage.mkdir()
            with sqlite3.connect(stage/'gate-a-issue30.sqlite') as target:
                original.db.backup(target)
            with closing(StageLedger(stage, original.plan)) as ledger:
                copy_before = runtime.snapshot(ledger); denied = []
                for value in (SELECTION_VERSION, None, 'unknown-selection-version'):
                    manifest = copy.deepcopy(latest['manifest']); manifest[KEY] = value
                    try:
                        ledger.register_run('offline-new-policy-denial', manifest)
                    except ValueError as exc:
                        assert str(exc) == 'priority_representation_manifest_changed'
                        denied.append(str(exc))
                    else:
                        raise AssertionError('spent_window_admitted_new_policy')
                assert runtime.snapshot(ledger) == copy_before
            assert journals == {k: table_hashes(c['store'].connection) for k, c in contexts.items()}
            assert runtime.snapshot(original) == before
            report = {'status': 'PASS_READONLY_HISTORY_AND_COPY_DENIAL_ONLY', 'api_calls': 0,
                'historical_freeze_sha256': digest(frozen), 'current_execution_freeze': False,
                'contexts_rebound': len(contexts), 'relation_replays': replayed, 'history': history,
                'old_semantic_decisions': decisions, 'latest_failed_plan_raw_refs_preserved': True,
                'latest_qualification_candidate_rejected': True, 'copy_rejections': denied,
                'original_ledger_and_journals_unchanged': True, 'copy_unchanged': True,
                'stage': {k: before[k] for k in ('requests', 'runs', 'occupied_micros', 'input_tokens',
                    'output_tokens', 'ledger_fingerprint', 'plan_sha256')},
                'old_unknown_count': len(before['unknowns']), 'new_paid_window_authorized': False,
                'semantic_acceptance': False}
            entry.write_new(args.output/'receipt.json', report)
            print(json.dumps(report, ensure_ascii=False))
        finally:
            for c in contexts.values():
                c['store'].close()


if __name__ == '__main__':
    with patch.object(socket.socket, 'connect', deny), patch.object(entry.HTTPSJSONTransport, 'post', deny):
        main()
