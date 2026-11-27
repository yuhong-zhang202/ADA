"""Validate the dedicated code review and the same reviewer's final evidence readback."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import subprocess

from ada.adapters.catalog import digest
from ada.state import plan_link_window as historical_window, incremental_window as incremental

EVIDENCE = 'docs/reports/gate_a_plan_link_launch_evidence.json'


def initial_prompt(root, base_tree, target_tree, window=historical_window):
    from ada.cli_gate_a_priority import selection_review_prompt
    prompt, checksum = selection_review_prompt(root, base_tree, target_tree, source_edges=True)
    prefix = ("Review only the qualification window approved in docs/GATE_A_PLAN_LINK_WINDOW_PROPOSAL.md. "
              "Use read-only tools. Do not open private scoring, previous candidates, provider keys or run a paid model.\n")
    if window is incremental:
        prefix = ("Review the two scoped product changes and one fresh qualification approved in "
                  "docs/GATE_A_INCREMENTAL_QUALIFICATION.md. Inspect source and tests. Read-only tools only. "
                  "Do not open private scoring, candidates, provider keys or send a paid request.\n")
    return prefix + prompt.replace('source-edges-window diff', 'plan-link qualification diff', 1), checksum


def closure_prompt(root, original_tree, final_tree, window=historical_window):
    diff = subprocess.check_output(['git', '--no-replace-objects', 'diff', '--no-ext-diff', '--no-textconv',
        '--full-index', '--binary', original_tree, final_tree, '--'], cwd=root).decode()
    return (f'复核同一资格启动审查从 {original_tree} 到 {final_tree} 的完整差异及受影响路径。'
            '核对原审查每项意见、最终执行冻结、容量和账本副本。仅使用只读工具，不打开私有评分、历史候选或凭据，不调用付费模型。'
            f'请亲自用只读工具读 {window.DIRECTORY}/launch/capacity.json 及 {window.DIRECTORY}/launch/copy.json，'
            '实际计算这两份原始文件的 SHA-256，核对三组容量、已结算恢复、完整路径停止、原账本未写入。'
            '仅返回 JSON，包含 decision（READY 或 BLOCKED）、final_tree、capacity_sha256、copy_sha256、'
            'findings（依次对应首轮每项意见，含 disposition 为 FIXED、NONBLOCKING 或 OPEN，及 reason）、'
            'remaining（仍未解决的实质问题数组）。无法查实则 BLOCKED。\n' + diff).strip()


def checked_evidence(root, final_tree, code, freeze):
    from ada.cli_gate_a_priority import read_bytes
    window = incremental.latest(freeze)
    evidence_path = incremental.EVIDENCE if window is incremental else EVIDENCE
    trusted = json.loads(subprocess.check_output(
        ['git', '--no-replace-objects', 'cat-file', 'blob', final_tree + ':' + evidence_path], cwd=root))
    if trusted['freeze_sha256'] != digest(freeze) or trusted['code_sha256'] != digest(code):
        raise ValueError('plan_link_evidence_freeze_changed')
    files = {}
    for name in ('capacity', 'copy'):
        raw = read_bytes(window.DIRECTORY / 'launch' / (name + '.json'))
        files[name] = hashlib.sha256(raw).hexdigest()
        value = json.loads(raw)
        if (trusted[name + '_sha256'] != files[name] or value['freeze_sha256'] != digest(freeze)
                or value['code_sha256'] != digest(code) or value['model_api_calls'] != 0):
            raise ValueError('plan_link_evidence_file_changed')
        if name == 'copy':
            if not all(value[key] is True for key in ('original_unchanged', 'settled_reused', 'full_stopped',
                    'new_unknown_stopped', 'history_sealed', 'budget_rejected')):
                raise ValueError('plan_link_ledger_copy_incomplete')
        else:
            for matrix in ('ordinary', 'roles', 'links'):
                expected = value['matrices'][matrix]
                data = read_bytes(window.DIRECTORY / 'launch' / (matrix + '.json'), 4194304)
                if (hashlib.sha256(data).hexdigest() != expected['sha256'] or expected['shapes'] != 861
                        or expected['expected_stops'] != 48 or expected['rejected_extremes'] != 6
                        or (matrix != 'ordinary' and expected['supplemental'] != 72)):
                    raise ValueError('plan_link_capacity_matrix_changed')
    return files


def require_review(root, code, freeze):
    from ada.cli_gate_a import git
    from ada.cli_gate_a_priority import read_bytes, verify_selection_review_checkout
    root = Path(root)
    window = incremental.latest(freeze)
    receipt = json.loads(read_bytes(root / window.LAUNCH_RECEIPT))
    original, final = receipt['reviewed_commit'], receipt['final_reviewed_commit']
    if any(not re.fullmatch(r'[0-9a-f]{40}', oid) for oid in (original, final)):
        raise PermissionError('plan_link_launch_commit_required')
    original_tree, final_tree, base_tree = (
        git(root, '--no-replace-objects', 'rev-parse', commit + '^{tree}') for commit in (original, final, window.BASE))
    scope = window.DIRECTORY / 'review-tree'
    if (git(root, '--no-replace-objects', 'rev-list', '--parents', '-n', '1', original).split() != [original, window.BASE]
            or git(scope, '--no-replace-objects', 'rev-parse', 'HEAD') != original
            or git(scope, 'status', '--porcelain', '--untracked-files=all', '--ignored')
            or git(scope, 'config', '--local', '--bool', '--get', 'core.useReplaceRefs') != 'false'
            or git(scope, 'for-each-ref', '--format=%(refname)', 'refs/replace')
            or git(root, '--no-replace-objects', 'diff', '--no-renames', '--name-only', final_tree,
                   'HEAD^{tree}', '--') not in {'', window.LAUNCH_RECEIPT}):
        raise PermissionError('plan_link_launch_checkout_changed')
    verify_selection_review_checkout(scope, original_tree)
    evidence = checked_evidence(root, final_tree, code, freeze)
    session = receipt['review_session_id']
    path = Path(receipt['review_rollout_path'])
    if (not re.fullmatch(r'[0-9a-f-]{36}', session) or len(path.parts) != 4
            or not re.fullmatch(r'[0-9]{4}/[0-9]{2}/[0-9]{2}/rollout-[0-9T:-]+-' + re.escape(session) + r'\.jsonl', str(path))):
        raise PermissionError('plan_link_native_review_required')
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    raw = read_bytes(home / '.codex/sessions' / path, 16777216)
    if hashlib.sha256(raw).hexdigest() != receipt['review_rollout_sha256']:
        raise PermissionError('plan_link_native_review_changed')
    events = [json.loads(line) for line in raw.splitlines()]
    meta = [e['payload'] for e in events if e['type'] == 'session_meta']
    turns = [e['payload'] for e in events if e['type'] == 'event_msg' and e['payload'].get('type') == 'task_complete']
    prompts = [i['text'].strip() for e in events if e['type'] == 'response_item' and e['payload'].get('role') == 'user'
               for i in e['payload'].get('content', []) if i.get('type') == 'input_text']
    models = [e['payload'].get('model') for e in events if e['type'] == 'turn_context']
    expected_initial, _ = initial_prompt(root, base_tree, original_tree, window)
    if (len(meta) != 1 or meta[0].get('source') != {'subagent': 'review'} or meta[0].get('id') != session
            or meta[0].get('cwd') != str(scope.resolve()) or meta[0].get('git', {}).get('commit_hash') != original
            or len(turns) < 2 or not models or any(m != 'gpt-6.1-sol' for m in models)
            or expected_initial not in prompts or prompts[-1] != closure_prompt(root, original_tree, final_tree, window)):
        raise PermissionError('plan_link_review_scope_changed')
    initial = json.loads(turns[0]['last_agent_message'])
    final_answer = json.loads(turns[-1]['last_agent_message'])
    if (not isinstance(initial.get('findings'), list) or final_answer.get('decision') != 'READY'
            or final_answer.get('remaining') != [] or final_answer.get('final_tree') != final_tree
            or any(final_answer.get(k + '_sha256') != h for k, h in evidence.items())
            or len(final_answer['findings']) != len(initial['findings'])
            or any(v['disposition'] not in ('FIXED', 'NONBLOCKING') or not v['reason'].strip()
                   for v in final_answer['findings'])):
        raise PermissionError('plan_link_review_not_ready')
    # Evidence values must appear in a tool result in the final review turn, not only its answer.
    last_start = max(i for i,e in enumerate(events) if e['type'] == 'turn_context')
    observed = '\n'.join(json.dumps(e['payload'], ensure_ascii=False) for e in events[last_start:]
        if e['type'] == 'response_item' and e['payload'].get('type') in ('function_call_output', 'custom_tool_call_output'))
    if any(h not in observed for h in evidence.values()):
        raise PermissionError('plan_link_native_evidence_readback_missing')
    return dict(code_sha256=digest(code), reviewed_commit=final,
                review_rollout_sha256=receipt['review_rollout_sha256'], paid_execution=True)
