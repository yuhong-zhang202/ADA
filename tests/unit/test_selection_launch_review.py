import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import priority_delivery_runtime as runtime


def test_missing_review_blocks_selection_session_before_ledger_access(tmp_path, monkeypatch):
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {
        'selection_successor': {}, 'qualification': {}, 'code': {},
    })

    def forbidden(*args):
        pytest.fail('review check must run before opening the ledger')

    monkeypatch.setattr(entry, 'StageLedger', forbidden)
    monkeypatch.setattr(entry, 'ReadOnlyLedger', forbidden)
    with pytest.raises(PermissionError, match='launch_review_required'):
        with entry.session(tmp_path, tmp_path, tmp_path, tmp_path, execute=True, mutate=True):
            pytest.fail('unreviewed window opened')


def test_receipt_must_match_reviewed_code_and_actual_log(tmp_path, monkeypatch):
    from ada import cli_gate_a

    code = {'src/ada/cli_gate_a_priority.py': 'a' * 64}
    app_home = tmp_path / 'app-home'
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(entry.pwd, 'getpwuid', lambda uid: SimpleNamespace(pw_dir=str(app_home)))
    path = tmp_path / 'docs/reports/gate_a_selection_window_review.json'
    path.parent.mkdir(parents=True)
    commit = 'a' * 40
    head = 'b' * 40
    session_id = 'software-review-session'
    relative = '2026/11/08/rollout-software-review-session.jsonl'
    rollout = app_home / '.codex/sessions' / relative
    rollout.parent.mkdir(parents=True)
    base = runtime.SELECTION_AUTHORIZATION['proposal_commit']
    receipt = {'decision': 'PASS_NO_OPEN_FINDINGS', 'reviewed_commit': commit, 'reviewed_head': head,
               'review_session_id': session_id,
               'review_rollout_path': relative,
               'proposal_sha256': runtime.SELECTION_AUTHORIZATION['proposal_sha256'],
               'reviewed_code_sha256': digest(code)}

    def record(verdict, extra=''):
        events = [
            {'type': 'session_meta', 'payload': {'source': {'subagent': 'review'}, 'id': session_id,
                'cwd': str(tmp_path.resolve()), 'git': {'commit_hash': head}}},
            {'type': 'response_item', 'payload': {'role': 'user', 'content': [{'type': 'input_text',
                'text': f'Review the code changes introduced by commit {commit}. '
                        f'Provide prioritized, actionable findings.{extra}'}]}},
            {'type': 'event_msg', 'payload': {'type': 'task_complete',
                'last_agent_message': json.dumps(verdict)}},
        ]
        raw = ('\n'.join(json.dumps(item) for item in events) + '\n').encode()
        rollout.write_bytes(raw)
        path.write_text(json.dumps(dict(receipt, review_rollout_sha256=sha256(raw).hexdigest())))

    record({'overall_correctness': 'patch is correct', 'findings': []})
    monkeypatch.setattr(cli_gate_a, 'git', lambda root, command, *args:
                        f'{commit} {base}' if command == 'rev-list' else '')
    assert entry.require_selection_review(tmp_path, code) == digest(code)
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(tmp_path, {})
    record({'overall_correctness': 'patch is incorrect', 'findings': [{'title': 'P1'}]})
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(tmp_path, code)
    record({'overall_correctness': 'patch is correct', 'findings': []}, ' Only review documentation.')
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(tmp_path, code)
    record({'overall_correctness': 'patch is correct', 'findings': []})
    workspace_copy = tmp_path / '.codex/sessions' / relative
    workspace_copy.parent.mkdir(parents=True)
    rollout.rename(workspace_copy)
    with pytest.raises(PermissionError, match='launch_review_required'):
        entry.require_selection_review(tmp_path, code)


def test_first_selection_amendment_cannot_run_from_review_command(tmp_path, monkeypatch):
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {
        'selection_successor': {}, 'qualification': {}, 'code': {},
    })
    monkeypatch.setattr(entry, 'require_selection_review', lambda *args: 'f' * 64)
    monkeypatch.setattr(entry, 'ReadOnlyLedger', lambda *args:
                        SimpleNamespace(plan={'version': runtime.VERSION}, close=lambda: None))

    def forbidden(*args):
        pytest.fail('review command opened a writer before qualification started')

    monkeypatch.setattr(entry, 'StageLedger', forbidden)
    with pytest.raises(PermissionError, match='first_qualification_start_required'):
        with entry.session(tmp_path, tmp_path, tmp_path, tmp_path, execute=True, mutate=True):
            pytest.fail('review command created a window')


@pytest.mark.parametrize('value', [None, ' ', 'invalid\nheader', 'invalid\x7fheader'])
def test_unusable_launch_credential_cannot_consume_unique_run(tmp_path, monkeypatch, value):
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {
        'selection_successor': {}, 'qualification': {}, 'code': {},
    })
    monkeypatch.setattr(entry, 'require_selection_review', lambda *args: 'f' * 64)
    name = entry.configuration(entry.policy.QUALIFICATION).credential_ref[4:]
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)

    def forbidden(*args):
        pytest.fail('missing credential reached the ledger')

    monkeypatch.setattr(entry, 'StageLedger', forbidden)
    monkeypatch.setattr(entry, 'ReadOnlyLedger', forbidden)
    with pytest.raises(PermissionError, match='credential_unavailable'):
        with entry.session(tmp_path, tmp_path, tmp_path, tmp_path, execute=True, mutate=True,
                           run_unit=entry.policy.QUALIFICATION):
            pytest.fail('window opened without a launch credential')
