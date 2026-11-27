"""The audit successor opens original journals and approval records read-only."""
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from ada import cli_gate_a_priority as entry
from ada.state import priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadinessStore, ReadOnlyReadinessStore


def snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob('*') if p.is_file()}


@pytest.fixture
def journal(tmp_path):
    root = tmp_path.resolve() / 'runs'
    store = ReadinessStore(root)
    store.save({'fixture': 'original'})
    rid = store.run_id
    store.close()
    return root, rid


def test_missing_lock_does_not_create_files(journal):
    root, rid = journal
    (root / rid / 'run.lock').unlink()
    before = snapshot(root)
    with pytest.raises(ValueError, match='read_only_existing_run_required'):
        ReadOnlyReadinessStore(root, rid)
    assert snapshot(root) == before


def test_existing_read_only_open_and_queries_change_no_bytes_or_mtimes(journal):
    root, rid = journal
    before = snapshot(root)
    store = ReadOnlyReadinessStore(root, rid)
    try:
        assert store.load() == {'fixture': 'original'}
        assert store.events() == []
        for operation in (lambda: store.save({}), lambda: store.append(None, 'bad', {}),
                          lambda: store.artifact('bad', {})):
            with pytest.raises(PermissionError, match='read_only_run_store'):
                operation()
        # Removing query_only does not turn a mode=ro connection into a writer.
        store.connection.execute('PRAGMA query_only=OFF')
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            store.connection.execute('DELETE FROM checkpoint')
    finally:
        store.close()
    assert snapshot(root) == before
    writer = ReadinessStore(root, rid)
    try:
        writer.save({'fixture': 'authorized active write'})
        assert writer.load()['fixture'] == 'authorized active write'
    finally:
        writer.close()


def test_read_only_open_cannot_steal_live_run_lock(journal):
    root, rid = journal
    writer = ReadinessStore(root, rid)
    before = snapshot(root)
    try:
        with pytest.raises(BlockingIOError):
            ReadOnlyReadinessStore(root, rid)
    finally:
        writer.close()
    assert snapshot(root) == before


@pytest.mark.parametrize('target', ['state.sqlite', 'run.lock'])
def test_symlinked_journal_inputs_rejected_without_writes(journal, target):
    root, rid = journal
    path = root / rid / target
    moved = root / (target + '.original')
    path.rename(moved)
    path.symlink_to(moved)
    before = snapshot(root)
    with pytest.raises(ValueError, match='read_only_existing_run_required'):
        ReadOnlyReadinessStore(root, rid)
    assert snapshot(root) == before


@pytest.mark.parametrize('change', ['conditions', 'proposal'])
def test_approved_review_conditions_are_bound_by_complete_hash(tmp_path, change):
    repo = Path(__file__).resolve().parents[2]
    for key in ('proposal_path', 'required_review_path'):
        relative = runtime.AUDIT_AUTHORIZATION[key]
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((repo / relative).read_bytes())
    assert len(entry.audit_approval(tmp_path)['conditions']) == 4
    if change == 'conditions':
        target = tmp_path / runtime.AUDIT_AUTHORIZATION['required_review_path']
        report = json.loads(target.read_bytes())
        report['conditions'] = []
        target.write_text(json.dumps(report))
        error = 'required_design_review_changed'
    else:
        target = tmp_path / runtime.AUDIT_AUTHORIZATION['proposal_path']
        target.write_text(target.read_text() + '\nChanged approved proposal.\n')
        error = 'approval_proposal_changed'
    with pytest.raises(ValueError, match=error):
        entry.audit_approval(tmp_path)
