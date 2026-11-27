"""Read historical records with current code; deny the new policy on a ledger copy."""
import argparse
import copy
from contextlib import closing
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
from unittest.mock import patch

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.adapters.relation_representation import KEY, SOURCE_EDGES_VERSION
from ada.agent.readiness import context
from ada.state import gate_a_delivery as delivery, priority_delivery_runtime as runtime
from ada.state.stage import StageLedger
from scripts.mapping_history_compatibility import table_hashes


def main():
    if not __debug__: raise RuntimeError('audit_requires_assertions_enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('stage', 'runs', 'freeze', 'output'): parser.add_argument('--'+key, type=Path, required=True)
    args = parser.parse_args(); args.output.mkdir()
    raw_freeze = args.freeze.read_bytes()
    frozen = json.loads(raw_freeze)
    assert digest(frozen) == '1664b4078150d8a793714cb82c65977da0a614b5767e8e440a2946f4e6e44527'
    # This is the actual retired launch material, not a current-code execution freeze.
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        before = runtime.snapshot(original); tables = table_hashes(original.db)
        contexts = entry.rebind_runs(original, frozen, args.runs, readonly=True)
        journals = {k: table_hashes(c['store'].connection) for k, c in contexts.items()}
        try:
            history = runtime.verify_history(original); replayed = []
            for c in contexts.values():
                state = c['store'].load()
                if not c.get('case') and state and state.get('relation_plan'):
                    delivery._replay(c['source'], state, c['store'].events(), c['model'].original_request_reader,
                                     require_complete=False)
                    replayed.append(c['store'].run_id)
                c['source'].check_unchanged()
                if c['knowledge'] is not None: c['knowledge'].check_current()
            latest = contexts[entry.policy.QUALIFICATION]; store = latest['store']; state = store.load()
            assert store.run_id == '66caaffd8e214059b475065535621f66'
            rid = store.run_id+':ada:0'; saved = original.request(rid)
            diagnostics = [e['payload'] for e in store.events() if e['kind']=='contract_diagnostics']
            assert len(diagnostics)==1 and diagnostics[0]['parent_request_id']==rid
            assert diagnostics[0]['parent_raw_sha256']==hashlib.sha256(saved['response'].encode()).hexdigest()
            envelope = context(latest['source'], state)
            decoded = latest['model'].original_request_reader(rid, envelope)
            adapter = latest['model'].model; adapter.bind_thin_request(rid)
            assert digest(adapter.project(copy.deepcopy(envelope))) == saved['projection']
            assert state['done'] and state['stop_reason']=='INCOMPLETE_MODEL_nonrepairable_contract_error'
            parameters = json.loads(decoded['host_interpretation']['raw'])['parameters']
            basis = {(sid, op['id']) for op in parameters['plan']['operations'] for sid in op['basis']['source_ids']}
            chosen = {(row['source_id'], op) for row in parameters['source_obligations'] for op in row['operation_ids']}
            assert len(chosen-basis)==8
            old_reviews = [json.loads(e['payload']['report_text'])['decision']
                for c in contexts.values() for e in c['store'].events() if e['kind']=='priority_review_completed']
            assert old_reviews == ['NOT_MET', 'NOT_MET']
            stage = args.output/'stage'; stage.mkdir()
            with sqlite3.connect(stage/'gate-a-issue30.sqlite') as target: original.db.backup(target)
            with closing(StageLedger(stage, original.plan)) as ledger:
                copy_before = table_hashes(ledger.db); denied = []
                for value in (SOURCE_EDGES_VERSION, None, 'unknown-source-edge-version'):
                    manifest = copy.deepcopy(latest['manifest']); manifest[KEY] = value
                    try: ledger.register_run('offline-source-edges-denial', manifest)
                    except ValueError as exc:
                        assert str(exc)=='priority_selection_manifest_changed'
                        denied.append({'representation': value, 'error': str(exc)})
                    else: raise AssertionError('spent_window_admitted_new_policy')
                assert table_hashes(ledger.db)==copy_before
            assert journals=={k: table_hashes(c['store'].connection) for k, c in contexts.items()}
            assert runtime.snapshot(original)==before and table_hashes(original.db)==tables
            report = {'version': 'source-edges-history-v1', 'historical_launch_freeze': True,
                'current_execution_freeze': False, 'contexts_rebound': len(contexts), 'relation_replays': replayed,
                'history': history, 'latest_failed_response_and_projection_preserved': True,
                'latest_invalid_links': len(chosen-basis), 'old_semantic_decisions': old_reviews,
                'copy_rejections': denied, 'original_ledger_and_journals_unchanged': True, 'copy_unchanged': True,
                'stage': {k: before[k] for k in ('requests','runs','occupied_micros','ledger_fingerprint','plan_sha256')},
                'old_unknown_count': len(before['unknowns']), 'new_paid_window_authorized': False,
                'api_calls': 0, 'semantic_acceptance': False}
            entry.write_new(args.output/'receipt.json', report)
            print(json.dumps(report, ensure_ascii=False))
        finally:
            for c in contexts.values(): c['store'].close()


if __name__=='__main__':
    def deny(*args, **kwargs): raise AssertionError('offline_history_network_forbidden')
    with patch.object(socket.socket, 'connect', deny), patch.object(entry.HTTPSJSONTransport, 'post', deny): main()
