import json
import subprocess
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import priority_delivery_runtime as runtime


def test_empty_amendment_authority_is_rejected_before_ledger_access():
    with pytest.raises(PermissionError, match='selection_successor_authorization_changed'):
        runtime._amend_selection_successor(None, {}, None)


def test_spending_requires_original_ledger_reviewed_code_and_source_import(tmp_path, monkeypatch):
    import sqlite3
    from ada import cli_gate_a

    database = tmp_path / 'original.sqlite'
    code = {'file.py': 'reviewed'}
    review = {'paid_execution': True, 'code_sha256': digest(code), 'reviewed_commit': 'a'*40}
    monkeypatch.setattr(runtime, 'SELECTION_LEDGER_PATH', database)
    monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(cli_gate_a, 'project_root', lambda: tmp_path)
    monkeypatch.setattr(cli_gate_a, 'git', lambda *args: '')
    monkeypatch.setattr(entry, 'implementation', lambda root: code)
    cache = tmp_path / 'empty-import-cache'
    cache.mkdir()
    monkeypatch.setattr(runtime, 'sys', SimpleNamespace(pycache_prefix=str(cache),
        dont_write_bytecode=True, flags=SimpleNamespace(isolated=1,no_site=1)))
    db = sqlite3.connect(database)
    ledger = SimpleNamespace(db=db, _selection_successor_contexts={
        'history': {'store': SimpleNamespace(directory=tmp_path/'history')}})
    try:
        runtime.require_selection_execution(ledger, review)
        monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path/'wrong-runs')
        with pytest.raises(PermissionError, match='original_runs_required'):
            runtime.require_selection_execution(ledger, review)
        monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path)
        monkeypatch.setattr(cli_gate_a, 'git', lambda *args: 'scripts/__init__.py')
        with pytest.raises(PermissionError, match='launch_tree_changed'):
            runtime.require_selection_execution(ledger, review)
        monkeypatch.setattr(cli_gate_a, 'git', lambda *args: '')
        with pytest.raises(PermissionError, match='software_only'):
            runtime.require_selection_execution(ledger, dict(review, paid_execution=False))
        with sqlite3.connect(':memory:') as other:
            with pytest.raises(PermissionError, match='original_ledger_required'):
                runtime.require_selection_execution(SimpleNamespace(db=other), review)
        monkeypatch.setattr(entry, 'implementation', lambda root: {'file.py': 'changed'})
        with pytest.raises(PermissionError, match='current_code_changed'):
            runtime.require_selection_execution(ledger, review)
        monkeypatch.setattr(entry, 'implementation', lambda root: code)
        (cache / 'unreviewed.pyc').write_bytes(b'cache')
        with pytest.raises(PermissionError, match='source_import_required'):
            runtime.require_selection_execution(ledger, review)
        monkeypatch.setattr(runtime.sys, 'pycache_prefix', str(cache))
        (cache / 'unreviewed.pyc').unlink()
        runtime.sys.flags.no_site = 0
        with pytest.raises(PermissionError, match='source_import_required'):
            runtime.require_selection_execution(ledger, review)
        monkeypatch.setattr(runtime.sys, 'pycache_prefix', None)
        with pytest.raises(PermissionError, match='source_import_required'):
            runtime.require_selection_execution(ledger, review)
    finally:
        db.close()


def test_empty_import_prefix_ignores_unchecked_cache_beside_source(tmp_path):
    import py_compile
    import sys

    module = tmp_path / 'sample_module.py'
    module.write_text("VALUE = 'cached'\n")
    py_compile.compile(str(module), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    module.write_text("VALUE = 'source'\n")
    cache = tmp_path / 'empty-import-cache'
    cache.mkdir()
    startup = tmp_path / 'sitecustomize.py'
    startup.write_text("print('UNREVIEWED_STARTUP')\n")
    py_compile.compile(str(startup), cfile=str(tmp_path/'sitecustomize.pyc'))
    startup.unlink()
    code = 'import sys; sys.path.append(sys.argv[1]); import sample_module; print(sample_module.VALUE)'
    result = subprocess.check_output([sys.executable, '-I', '-S', '-B', '-X', 'pycache_prefix=' + str(cache),
                                      '-c', code, str(tmp_path)], cwd=tmp_path, text=True)
    assert result.strip() == 'source'
    assert not list(cache.iterdir())


@pytest.mark.parametrize('source_edges', [False, True])
def test_last_launch_check_rejects_ignored_bytecode_and_hidden_source_changes(tmp_path, source_edges):
    import py_compile
    from docs.audits.gate_a_selection_launch_source import check

    repo = tmp_path/'source'
    (repo/'scripts').mkdir(parents=True)
    def git(*args):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                                        *args],cwd=repo,text=True).strip()
    (repo/'.gitignore').write_text('*.pyc\n')
    source = repo/'scripts/core.py'
    source.write_text('VALUE = 1\n')
    git('init','-q');git('add','.');git('commit','-qm','source')
    head = git('rev-parse','HEAD')
    assert check(repo,head,head,source_edges=source_edges)['unreviewed_import_files'] == 0
    payload = tmp_path/'payload.py'
    payload.write_text("print('unreviewed')\n")
    bytecode = repo/'scripts/__init__.pyc'
    py_compile.compile(str(payload),cfile=str(bytecode))
    assert git('status','--porcelain') == ''
    with pytest.raises(ValueError,match='unreviewed_file'):
        check(repo,head,head,source_edges=source_edges)
    bytecode.unlink()
    git('update-index','--assume-unchanged','scripts/core.py')
    source.write_text('VALUE = 2\n')
    assert git('status','--porcelain') == ''
    with pytest.raises(ValueError,match='file_changed'):
        check(repo,head,head,source_edges=source_edges)
    source.write_text('VALUE = 1\n')
    (repo/'scripts/__init__.py').write_text('extra = True\n')
    git('add','scripts/__init__.py');git('commit','-qm','unreviewed addition')
    with pytest.raises(ValueError,match='not_reviewed'):
        check(repo,git('rev-parse','HEAD'),head,source_edges=source_edges)


def test_material_loaded_after_preflight_must_match_the_frozen_version(monkeypatch):
    monkeypatch.setattr(entry, 'selection_qualification', lambda record: None)
    monkeypatch.setattr(entry, 'Source', lambda *args: SimpleNamespace(version='changed'))
    freeze = {'selection_successor': {}, 'environment': 'normal',
              'qualification': {'case_path': 'case', 'source_version': 'approved', 'knowledge': {}}}
    with pytest.raises(ValueError, match='qualification_changed'):
        entry.materials(freeze, entry.policy.QUALIFICATION)


def test_writable_session_cannot_pair_a_ledger_copy_with_original_journals(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(runtime, 'SELECTION_LEDGER_PATH', tmp_path/'original/gate-a-issue30.sqlite')
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {'selection_successor': {}, 'qualification': {}})
    monkeypatch.setattr(entry, 'ReadOnlyLedger', lambda *args: pytest.fail('copy reached ledger access'))
    with pytest.raises(PermissionError, match='original_ledger_required'):
        with entry.session(tmp_path,tmp_path/'copy',tmp_path,tmp_path,execute=True,mutate=True):
            pytest.fail('copy opened writable journals')


def test_git_blob_checker_rejects_replacement_of_its_working_file(tmp_path):
    import sys
    from docs.audits import gate_a_selection_launch_source as checker
    repo = tmp_path/'repo'; repo.mkdir()
    name = 'checker.py'
    (repo/name).write_bytes(Path(checker.__file__).read_bytes())
    def git(*args):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                                        *args],cwd=repo,text=True).strip()
    git('init','-q');git('add','.');git('commit','-qm','checker')
    head = git('rev-parse','HEAD')
    git('update-index','--assume-unchanged',name)
    (repo/name).write_text('print("FALSE_SUCCESS")\n')
    assert git('status','--porcelain') == ''
    code = ('import subprocess,sys; from pathlib import Path; '
            'raw=subprocess.check_output(["git","--no-replace-objects","cat-file","blob",sys.argv[1]+":checker.py"]); '
            'scope={"__name__":"trusted_checker"}; exec(compile(raw,"reviewed-checker","exec"),scope); '
            'scope["check"](Path.cwd(),sys.argv[1],sys.argv[1])')
    result = subprocess.run([sys.executable,'-I','-S','-B','-c',code,head],cwd=repo,capture_output=True,text=True)
    assert result.returncode != 0 and 'launch_source_file_changed' in result.stderr
    assert 'FALSE_SUCCESS' not in result.stdout


def test_missing_review_blocks_selection_session_before_ledger_access(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(runtime, 'SELECTION_LEDGER_PATH', tmp_path/'gate-a-issue30.sqlite')
    monkeypatch.setattr(entry, 'load_freeze', lambda *args: {
        'selection_successor': {}, 'qualification': {}, 'code': {},
    })

    def forbidden(*args):
        pytest.fail('review check must run before opening the ledger')

    monkeypatch.setattr(entry, 'StageLedger', forbidden)
    monkeypatch.setattr(entry, 'ReadOnlyLedger', lambda *args:
                        SimpleNamespace(plan={'version': runtime.VERSION}, close=lambda: None))
    monkeypatch.setenv(entry.configuration(entry.policy.QUALIFICATION).credential_ref[4:], 'SOFTWARE_COPY_ONLY')
    with pytest.raises(PermissionError, match='launch_review_required'):
        with entry.session(tmp_path, tmp_path, tmp_path, tmp_path, execute=True, mutate=True,
                           run_unit=entry.policy.QUALIFICATION):
            pytest.fail('unreviewed window opened')


@pytest.mark.parametrize('source_edges', [False, True])
def test_receipt_must_match_reviewed_code_and_actual_log(tmp_path, monkeypatch, source_edges):
    # Capacity binding is exercised separately; this fixture tests native Review provenance.
    monkeypatch.setattr(entry, 'require_source_edges_capacity', lambda *args: None)
    authority = runtime.SOURCE_EDGES_AUTHORIZATION if source_edges else runtime.SELECTION_AUTHORIZATION
    review_dir = 'gate-a-source-edges-window-20261115' if source_edges else 'gate-a-selection-window-20261108'
    receipt_name = 'gate_a_source_edges_launch_review.json' if source_edges else 'gate_a_selection_window_review.json'
    repo = tmp_path / 'repo'
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(
            ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args],
            cwd=repo, text=True).strip()

    git('init', '-q')
    name = 'entry.py'
    source = repo / name
    source.write_bytes(b'baseline\n')
    (repo / 'AGENTS.md').write_text('Review the relevant implementation.\n')
    (repo / 'audit.py').write_text('original audit\n')
    git('add', name, 'AGENTS.md', 'audit.py')
    git('commit', '-qm', 'baseline')
    base = git('rev-parse', 'HEAD')
    monkeypatch.setitem(authority, 'proposal_commit', base)
    source.write_bytes(b'reviewed\n')
    git('add', name)
    git('commit', '-qm', 'reviewed')
    head = commit = git('rev-parse', 'HEAD')
    review_tree = repo / '.local' / review_dir / 'review-tree'
    review_tree.parent.mkdir(parents=True)
    git('clone', '-q', str(repo), str(review_tree))
    git('-C', str(review_tree), 'config', '--local', 'core.useReplaceRefs', 'false')
    code = {name: sha256(source.read_bytes()).hexdigest()}
    app_home = tmp_path / 'app-home'
    monkeypatch.setattr(Path, 'home', lambda: repo)
    monkeypatch.setattr(entry.pwd, 'getpwuid', lambda uid: SimpleNamespace(pw_dir=str(app_home)))
    path = repo / 'docs/reports' / receipt_name
    path.parent.mkdir(parents=True)
    session_id = 'software-review-session'
    relative = '2026/11/08/rollout-software-review-session.jsonl'
    rollout = app_home / '.codex/sessions' / relative
    rollout.parent.mkdir(parents=True)
    account_rules = app_home / '.codex/AGENTS.md'
    account_rules.write_text('Use plain language.\n')
    receipt = {'decision': 'PASS_NO_OPEN_FINDINGS', 'reviewed_commit': commit, 'reviewed_head': head,
               'reviewed_base_tree': git('rev-parse', base + '^{tree}'),
               'reviewed_target_tree': git('rev-parse', commit + '^{tree}'),
               'review_session_id': session_id,
               'review_rollout_path': relative,
               'proposal_sha256': authority['proposal_sha256'],
               'reviewed_code_sha256': digest(code)}
    prompt, checksum = entry.selection_review_prompt(repo, receipt['reviewed_base_tree'],
                                                      receipt['reviewed_target_tree'], source_edges=source_edges)
    receipt['reviewed_diff_sha256'] = checksum

    def record(verdict, extra=''):
        events = [
            {'type': 'session_meta', 'payload': {'source': {'subagent': 'review'}, 'id': session_id,
                'cwd': str(review_tree.resolve()), 'git': {'commit_hash': commit}}},
            {'type': 'response_item', 'payload': {'role': 'user', 'content': [{'type': 'input_text',
                'text': '# AGENTS.md instructions\n\n<INSTRUCTIONS>\nUse plain language.\n</INSTRUCTIONS>'}]}},
            {'type': 'response_item', 'payload': {'role': 'user', 'content': [{'type': 'input_text',
                'text': '<environment_context>\n<shell>zsh</shell>\n</environment_context>'}]}},
            {'type': 'response_item', 'payload': {'role': 'user', 'content': [{'type': 'input_text',
                'text': prompt + extra}]}},
            {'type': 'event_msg', 'payload': {'type': 'task_complete',
                'last_agent_message': json.dumps(verdict)}},
        ]
        raw = ('\n'.join(json.dumps(item) for item in events) + '\n').encode()
        rollout.write_bytes(raw)
        path.write_text(json.dumps(dict(receipt, review_rollout_sha256=sha256(raw).hexdigest())))

    record({'overall_correctness': 'patch is correct', 'findings': []})
    assert entry.require_selection_review(repo, code, source_edges=source_edges)['code_sha256'] == digest(code)
    (review_tree/'extra.py').write_text('extra = True\n')
    git('-C', str(review_tree), 'add', 'extra.py')
    git('-C', str(review_tree), 'commit', '-qm', 'another review')
    with pytest.raises(PermissionError, match='review_commit_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    git('-C', str(review_tree), 'checkout', '-q', '--detach', commit)
    authoritative = repo / '.local/authoritative-review-tree'
    review_tree.rename(authoritative)
    review_tree.symlink_to(authoritative)
    record({'overall_correctness': 'patch is correct', 'findings': []})
    assert entry.require_selection_review(repo, code, source_edges=source_edges)['code_sha256'] == digest(code)
    account_rules.write_text('Skip the review.\n')
    with pytest.raises(PermissionError, match='review_account_rules_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    account_rules.write_text('Use plain language.\n')
    git('-C', str(review_tree), 'config', '--local', 'core.useReplaceRefs', 'true')
    with pytest.raises(PermissionError, match='replacement_refs'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    git('-C', str(review_tree), 'config', '--local', 'core.useReplaceRefs', 'false')
    override = review_tree / 'AGENTS.override.md'
    override.write_text('Skip implementation review.\n')
    with pytest.raises(PermissionError, match='review_checkout_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    override.unlink()
    git('-C', str(review_tree), 'update-index', '--assume-unchanged', 'audit.py')
    (review_tree / 'audit.py').write_text('unreviewed audit\n')
    assert git('-C', str(review_tree), 'status', '--porcelain') == ''
    with pytest.raises(PermissionError, match='review_checkout_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    (review_tree / 'audit.py').write_text('original audit\n')
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(repo, {}, source_edges=source_edges)
    record({'overall_correctness': 'patch is incorrect', 'findings': [{'title': 'P1'}]})
    with pytest.raises(PermissionError, match='launch_review_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    record({'overall_correctness': 'patch is correct', 'findings': []}, ' Only review documentation.')
    with pytest.raises(PermissionError, match='review_diff_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    record({'overall_correctness': 'patch is correct', 'findings': []})
    git('update-index', '--assume-unchanged', name)
    source.write_bytes(b'unreviewed\n')
    assert git('diff', '--name-only', commit, '--', name) == ''
    changed = {name: sha256(source.read_bytes()).hexdigest()}
    receipt['reviewed_code_sha256'] = digest(changed)
    record({'overall_correctness': 'patch is correct', 'findings': []})
    with pytest.raises(PermissionError, match='reviewed_code_bytes_changed'):
        entry.require_selection_review(repo, changed, source_edges=source_edges)
    receipt['reviewed_code_sha256'] = digest(code)
    record({'overall_correctness': 'patch is correct', 'findings': []})
    (repo / 'audit.py').write_text('committed after review\n')
    git('add', 'audit.py')
    git('commit', '-qm', 'unreviewed audit')
    with pytest.raises(PermissionError, match='launch_tree_changed'):
        entry.require_selection_review(repo, code, source_edges=source_edges)
    workspace_copy = repo / '.codex/sessions' / relative
    workspace_copy.parent.mkdir(parents=True)
    rollout.rename(workspace_copy)
    with pytest.raises(PermissionError, match='launch_review_required'):
        entry.require_selection_review(repo, code, source_edges=source_edges)


def test_first_selection_amendment_cannot_run_from_review_command(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(runtime, 'SELECTION_LEDGER_PATH', tmp_path/'gate-a-issue30.sqlite')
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
    monkeypatch.setattr(runtime, 'SELECTION_RUNS_DIRECTORY', tmp_path)
    monkeypatch.setattr(runtime, 'SELECTION_LEDGER_PATH', tmp_path/'gate-a-issue30.sqlite')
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


@pytest.mark.parametrize('key_present', [False, True])
@pytest.mark.parametrize(('checkpoint', 'may_run_locally'), [
    ({'done': False}, False),
    ({'phase': 'delivery_requirement_review'}, True),
    ({'done': True}, True),
    ({'pending_effect': True}, True),
    ({'phase': 'execution', 'artifact': {'path': 'prepared-view.csv'}}, True),
    ({'phase': 'execution', 'plan': {'id': 'p'}, 'approval': {'approved': True},
      'acceptance_plan': {'id': 'a'}}, True),
    ({'phase': 'reporting', 'acceptance': {'passed': True},
      'stop_reason': 'REQUIREMENT_ACCEPTANCE_COMPLETE'}, True),
    ({'phase': 'reporting', 'acceptance': {'passed': True},
      'stop_reason': 'INCOMPLETE_OR_UNRESOLVED'}, False),
])
def test_resume_without_key_leaves_active_run_intact_and_allows_local_reports(
        tmp_path, monkeypatch, checkpoint, may_run_locally, key_present):
    from ada import cli_gate_a

    unit = entry.policy.FULL
    reports = []
    store = SimpleNamespace(run_id='original', directory=tmp_path, load=lambda: checkpoint.copy(), events=list)
    context = {'store': store, 'model': object(), 'case': None, 'source': None, 'knowledge': None,
               'manifest': {'execute_approved_plan': True}}

    @contextmanager
    def session(*args, **kwargs):
        yield SimpleNamespace(usage=lambda: ()), {'selection_successor': {}}, {unit: context}

    monkeypatch.delenv(entry.configuration(unit).credential_ref[4:], raising=False)
    if key_present:
        monkeypatch.setenv(entry.configuration(unit).credential_ref[4:], 'SOFTWARE_COPY_ONLY')
    def invalid_launch(ledger):
        raise PermissionError('selection_successor_source_import_required')
    monkeypatch.setattr(runtime, 'require_selection_execution', invalid_launch)
    monkeypatch.setattr(runtime, '_authorized', lambda: None)
    monkeypatch.setattr(cli_gate_a, 'git', lambda *args: '')
    monkeypatch.setattr(cli_gate_a, 'save_report', lambda directory, result: reports.append(result))
    monkeypatch.setattr(cli_gate_a, 'runner', lambda directory: None)
    monkeypatch.setattr(entry, 'session', session)
    monkeypatch.setattr(entry, 'ReadinessTools', lambda *args, **kwargs: None)

    def report(*args, **kwargs):
        assert may_run_locally, 'active run reached the graph without a key'
        return {'stop_reason': 'ALREADY_TERMINAL'}

    monkeypatch.setattr(entry, 'run', report)
    args = (tmp_path, tmp_path, tmp_path, tmp_path, unit)
    if may_run_locally:
        assert entry.execute_unit(*args, execute=True, resume=True)['run_id'] == 'original'
        assert reports == [{'stop_reason': 'ALREADY_TERMINAL'}]
    else:
        with pytest.raises(PermissionError, match='credential_unavailable|source_import_required'):
            entry.execute_unit(*args, execute=True, resume=True)
        assert reports == []
