"""Check the actual isolated checkout immediately before loading the API Key.

Run with Python -I -S. This checker imports only the standard library, never ADA
or a module from the checkout it is inspecting. The host account, interpreter,
Git and installed dependencies are trusted; concurrent host tampering is outside
this task's boundary.
"""
import argparse
from hashlib import sha1
import json
from pathlib import Path
import subprocess
import sqlite3

ORIGINAL_LEDGER = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.local/gate-a-stage-issue30/gate-a-issue30.sqlite')


def check(root, expected_head, reviewed_commit):
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=root)

    if git('rev-parse', 'HEAD').decode().strip() != expected_head:
        raise ValueError('launch_source_head_changed')
    changes = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--name-only', '-z',
                  reviewed_commit+'^{tree}', 'HEAD^{tree}', '--')
    if changes not in {b'', b'docs/reports/gate_a_selection_window_review.json\0'}:
        raise ValueError('launch_source_not_reviewed')
    if git('status', '--porcelain', '--untracked-files=all'):
        raise ValueError('launch_source_dirty')
    extras = set(git('ls-files', '--others', '--ignored', '--exclude-standard', '-z').split(b'\0')) - {b''}
    allowed = {b'.local/gate-a-selection-qualification-20261029/interface-freeze.json',
               b'.local/gate-a-selection-window-20261108/review-tree'}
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--reviewed-commit', required=True)
    args = parser.parse_args()
    with sqlite3.connect(ORIGINAL_LEDGER.as_uri()+'?mode=ro',uri=True) as db:
        plan = json.loads(db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0])
    if ('selection_successor' in plan
            and args.reviewed_commit != plan['selection_successor']['launch_review']['reviewed_commit']):
        raise ValueError('launch_source_review_anchor_changed')
    print(json.dumps(check(args.root, args.head, args.reviewed_commit)))
