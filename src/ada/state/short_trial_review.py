"""Read the native review in an isolated, clean checkout before an original-ledger trial."""
import json
import os
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from ada.state import plan_link_window

DIRECTORY = plan_link_window.ORIGINAL_ROOT / '.local/gate-a-short-links-20261127'
CHECKOUT = DIRECTORY / 'review-tree'


def git(*arguments):
    return subprocess.check_output(['git','--no-replace-objects',*arguments],cwd=CHECKOUT,text=True).strip()


def verify():
    if (Path(__file__).resolve().parents[3]!=CHECKOUT.resolve() or not sys.flags.isolated
            or not sys.flags.no_site or not sys.dont_write_bytecode
            or git('status','--porcelain','--ignored','--untracked-files=all')):
        raise PermissionError('diagnostic_clean_reviewed_sources_required')
    head = git('rev-parse','HEAD')
    sid = (DIRECTORY/'review-session').read_text().strip()
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',sid):
        raise PermissionError('diagnostic_native_review_required')
    journal_root = Path.home()/'.codex/sessions'
    files = list(journal_root.glob('*/*/*/rollout-*-'+sid+'.jsonl'))
    if len(files)!=1 or files[0].is_symlink() or files[0].stat().st_uid!=os.getuid():
        raise PermissionError('diagnostic_native_review_unavailable')
    raw = files[0].read_bytes()
    events = [json.loads(l) for l in raw.splitlines()]
    meta = [x['payload'] for x in events if x['type']=='session_meta']
    done = [x['payload'] for x in events if x['type']=='event_msg' and x['payload']['type']=='task_complete']
    if (len(meta)!=1 or meta[0].get('source')!={'subagent':'review'} or meta[0].get('id')!=sid
            or meta[0].get('cwd')!=str(CHECKOUT) or meta[0].get('git',{}).get('commit_hash')!=head or len(done)!=1):
        raise PermissionError('diagnostic_exact_tree_review_required')
    # A custom native review prompt names the exact base and target. The previous
    # result cannot be relabeled as a review of an updated source tree.
    from ada.state.short_trial_budget import BASE
    prompts = [part.get('text','') for e in events if e.get('type')=='response_item'
               and e['payload'].get('role')=='user' for part in e['payload'].get('content',[])]
    if not any('git diff '+BASE+' '+head in prompt for prompt in prompts):
        raise PermissionError('diagnostic_review_range_changed')
    verdict = json.loads(done[0]['last_agent_message'])
    if verdict.get('overall_correctness')!='patch is correct' or verdict.get('findings')!=[]:
        raise PermissionError('diagnostic_review_findings_open')
    return dict(reviewed_commit=head,base=BASE,review_session=sid,review_rollout_sha256=sha256(raw).hexdigest())
