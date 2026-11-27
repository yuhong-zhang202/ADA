"""Check the actual isolated checkout immediately before loading the API Key.

Run the immutable reviewed Git blob with Python -I -S, not this working file.
The operator independently verifies that blob's commit against the actual native
Review before choosing the literal launch anchor. Only after all checkout bytes
pass does the initial launch import ADA to verify the original Review, still
before loading the Key. The host account, interpreter,
Git and installed dependencies are trusted; concurrent host tampering is outside
this task's boundary.
"""
import argparse
from hashlib import sha1, sha256
import json
from pathlib import Path
import subprocess
import sqlite3
import sys

ORIGINAL_LEDGER = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.local/gate-a-stage-issue30/gate-a-issue30.sqlite')
SOURCE_EDGES_HOST_RUBRIC = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/issue32-plus-controlled/.local/gate-a-source-edges-qualification-20261115/host-rubric.json')
SOURCE_EDGES_EXECUTION_FREEZE = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/issue32-plus-controlled/.local/gate-a-source-edges-window-20261115/launch-18/freeze.json')


def check(root, expected_head, reviewed_commit, *, source_edges=False, plan_links=False, incremental=False):
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=root)

    if git('rev-parse', 'HEAD').decode().strip() != expected_head:
        raise ValueError('launch_source_head_changed')
    changes = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--name-only', '-z',
                  reviewed_commit+'^{tree}', 'HEAD^{tree}', '--')
    receipt = (b'docs/reports/gate_a_source_edges_launch_review.json\0' if source_edges
               else b'docs/reports/gate_a_selection_window_review.json\0')
    if plan_links:
        receipt = b'docs/reports/gate_a_plan_link_launch_review.json\0'
    if incremental:
        receipt = b'docs/reports/gate_a_incremental_launch_review.json\0'
    if changes not in {b'', receipt}:
        raise ValueError('launch_source_not_reviewed')
    if git('status', '--porcelain', '--untracked-files=all'):
        raise ValueError('launch_source_dirty')
    extras = set(git('ls-files', '--others', '--ignored', '--exclude-standard', '-z').split(b'\0')) - {b''}
    allowed = {b'.local/gate-a-selection-qualification-20261029/interface-freeze.json',
               b'.local/gate-a-selection-window-20261108/review-tree'}
    if source_edges:
        allowed = {b'.local/gate-a-source-edges-qualification-20261115/interface-freeze.json',
                   b'.local/gate-a-source-edges-window-20261115/review-tree'}
    if plan_links or incremental:
        allowed = set()
    if not extras <= allowed:
        raise ValueError('launch_source_unreviewed_file')
    entries = git('ls-tree', '-rz', '--full-tree', 'HEAD').split(b'\0')[:-1]
    for entry in entries:
        header, name = entry.split(b'\t', 1)
        mode, kind, oid = header.split()
        path = root / name.decode()
        if kind != b'blob' or mode not in {b'100644', b'100755'} or path.is_symlink() or not path.is_file():
            raise ValueError('launch_source_file_changed')
        raw = path.read_bytes()
        if (sha1(f'blob {len(raw)}\0'.encode() + raw).hexdigest().encode() != oid
                or bool(path.stat().st_mode & 0o100) != (mode == b'100755')):
            raise ValueError('launch_source_file_changed')
    return {'head': expected_head, 'reviewed_commit': reviewed_commit, 'tracked_files_verified': len(entries),
            'unreviewed_import_files': 0, 'model_api_calls': 0}


def source_edges_pre_key(root, freeze_path, plan, reviewed_commit, unit, *, runs, resume=False, plan_links=False, incremental=False):
    """Check the same freeze/unit/resume later passed to ADA, before credentials."""
    from ada.adapters.catalog import digest
    from ada.cli_gate_a import shared_stage
    from ada.cli_gate_a_priority import session, require_selection_review, implementation, require_source_edges_paid_resume
    from ada.state import priority_delivery_runtime as runtime, priority_delivery_budget as policy
    if unit not in {policy.QUALIFICATION, policy.FULL}:
        raise ValueError('source_edges_launch_unit_required')
    from ada.state import plan_link_window as linked
    from ada.state import incremental_window
    if incremental:
        linked = incremental_window
        plan_links = True
    if plan_links and unit != policy.QUALIFICATION:
        raise ValueError('plan_link_qualification_only')
    stage = shared_stage(root)
    if (stage / 'gate-a-issue30.sqlite').resolve() != ORIGINAL_LEDGER.resolve():
        raise ValueError('source_edges_launch_ledger_changed')
    if Path(runs).resolve() != runtime.SELECTION_RUNS_DIRECTORY.resolve():
        raise ValueError('selection_successor_original_runs_required')
    # Use the same read-only session as preflight; keep all live checks together.
    with session(root, stage, freeze_path, Path(runs)) as (ledger, freeze, contexts):
        if ledger.db.execute("SELECT 1 FROM requests WHERE status='PENDING' LIMIT 1").fetchone():
            raise ValueError('priority_request_billing_pending')
        if resume != (unit in contexts):
            raise ValueError('priority_existing_run_requires_resume' if unit in contexts else 'priority_resume_run_missing')
        policy._prerequisites(unit, runtime._checked(ledger)[2], runtime._admissions(ledger), ledger.plan['priority_policy'])
        if resume:
            checkpoint = contexts[unit]['store'].load() or {}
            require_source_edges_paid_resume(checkpoint, contexts[unit]['store'].events(), ledger=ledger)
    execution_path = linked.DIRECTORY/'launch/freeze.json' if plan_links else SOURCE_EDGES_EXECUTION_FREEZE
    if Path(freeze_path).resolve() != execution_path.resolve():
        raise ValueError('source_edges_launch_freeze_path_changed')
    key = linked.WINDOW if plan_links else 'source_edges_successor'
    if (linked.WINDOW in freeze) != plan_links or (incremental_window.WINDOW in freeze) != incremental:
        raise ValueError('launch_source_freeze_window_changed')
    if key in plan:
        window = plan[key]
        if (digest(freeze) != window['bridge']['current_workflow_freeze']
                or reviewed_commit != window['launch_review']['reviewed_commit']):
            raise ValueError('launch_source_execution_freeze_changed')
    else:
        review = require_selection_review(root, implementation(root), source_edges=True, freeze=freeze)
        if review['reviewed_commit'] != reviewed_commit:
            raise ValueError('launch_source_review_anchor_changed')
    # Host-only prerequisite: compare bytes, never add scoring text to ADA context.
    rubric = linked.RUBRIC_PATH if plan_links else SOURCE_EDGES_HOST_RUBRIC
    expected_rubric = linked.RUBRIC if plan_links else policy.SOURCE_EDGES_SUCCESSOR['qualification_rubric_sha256']
    if sha256(rubric.read_bytes()).hexdigest() != expected_rubric:
        raise ValueError('source_edges_host_rubric_changed')
    return digest(freeze)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--reviewed-commit', required=True)
    windows = parser.add_mutually_exclusive_group()
    windows.add_argument('--source-edges', action='store_true')
    windows.add_argument('--plan-links', action='store_true')
    windows.add_argument('--incremental', action='store_true')
    parser.add_argument('--freeze', type=Path)
    parser.add_argument('--unit', choices=['priority-qualification', 'priority-full-eight'])
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--runs', type=Path)
    args = parser.parse_args()
    is_edged = args.source_edges or args.plan_links or args.incremental
    if is_edged and (args.freeze is None or args.unit is None or args.runs is None):
        parser.error('the selected window requires execution --freeze, --unit and --runs')
    window = 'source_edges_successor' if args.source_edges else 'selection_successor'
    if args.plan_links:
        window = 'plan_link_successor'
    if args.incremental:
        window = 'incremental_successor'
    with sqlite3.connect(ORIGINAL_LEDGER.as_uri()+'?mode=ro',uri=True) as db:
        plan = json.loads(db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0])
    if (window in plan
            and args.reviewed_commit != plan[window]['launch_review']['reviewed_commit']):
        raise ValueError('launch_source_review_anchor_changed')
    result = check(args.root, args.head, args.reviewed_commit, source_edges=args.source_edges, plan_links=args.plan_links, incremental=args.incremental)
    if is_edged or window not in plan:
        sys.path.extend([str(args.root / 'src'), str(args.root),
            '/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.venv/lib/python3.12/site-packages'])
    if is_edged:
        result['execution_freeze_sha256'] = source_edges_pre_key(args.root, args.freeze, plan, args.reviewed_commit, args.unit, runs=args.runs, resume=args.resume, plan_links=args.plan_links, incremental=args.incremental)
        result['actual_execution_freeze_verified_before_key'] = True
    elif window not in plan:
        from ada.cli_gate_a_priority import require_selection_review, implementation
        review = require_selection_review(args.root, implementation(args.root), source_edges=args.source_edges)
        if review['reviewed_commit'] != args.reviewed_commit:
            raise ValueError('launch_source_review_anchor_changed')
        result['original_review_verified_before_key'] = True
    print(json.dumps(result))
