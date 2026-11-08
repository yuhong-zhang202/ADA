import json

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
    from hashlib import sha256
    from ada import cli_gate_a

    code = {'src/ada/cli_gate_a_priority.py': 'a' * 64}
    log = b'dedicated review passed'
    logs = tmp_path / '.local/gate-a-selection-window-20261108'
    logs.mkdir(parents=True)
    (logs / 'code-review-final.log').write_bytes(log)
    path = tmp_path / 'docs/reports/gate_a_selection_window_review.json'
    path.parent.mkdir(parents=True)
    receipt = {'decision': 'PASS_NO_OPEN_FINDINGS', 'reviewed_commit': 'a' * 40,
               'proposal_sha256': runtime.SELECTION_AUTHORIZATION['proposal_sha256'],
               'reviewed_code_sha256': digest(code), 'review_log_sha256': sha256(log).hexdigest()}
    path.write_text(json.dumps(receipt))
    monkeypatch.setattr(cli_gate_a, 'git', lambda *args: '')
    assert entry.require_selection_review(tmp_path, code) == digest(code)
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(tmp_path, {})
    (logs / 'code-review-final.log').write_bytes(log + b' altered')
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(tmp_path, code)
