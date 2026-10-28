"""Amend a fresh SQLite copy; never write the original ledger or call a provider."""
from pathlib import Path
from contextlib import closing
import argparse
import json
import shutil
import sqlite3
import socket
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.state import priority_delivery_runtime as runtime,priority_delivery_budget as policy
from ada.adapters.catalog import digest
from ada.state.readiness_store import ReadinessStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('root','stage','runs','old-freeze','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();args.output.mkdir()
    stage=args.output/'stage';stage.mkdir();runs=args.output/'runs'
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        before=runtime.snapshot(original)
        with sqlite3.connect(stage/'gate-a-issue30.sqlite') as target:original.db.backup(target)
    shutil.copytree(args.runs,runs)
    freeze=args.output/'freeze.json'
    prepared=entry.prepare_staging_successor(args.root,args.stage,freeze,args.old_freeze,args.runs)
    with entry.session(args.root,stage,freeze,runs,execute=True,mutate=True) as (ledger,frozen,contexts):
        plan,records,state=runtime._checked(ledger);future=policy.future_reservation(plan,records)
        assert state['accounted_micros']+future['protected_micros']==40486124
        assert future['protected_requests']==46
        assert ledger.plan['limits']['stage']['cost_micros']==41000000
        assert len(contexts)==11
        source,knowledge,case=entry.materials(frozen,policy.QUALIFICATION)
        manifest=entry.manifest_for(ledger,frozen,policy.QUALIFICATION,source,knowledge,case)
        assert manifest['relation_reasoning']=='relation-reasoning-v3'
        with closing(ReadinessStore(runs)) as store:
            ledger.register_run(store.run_id,manifest)
            assert runtime.request_config(ledger,store.run_id,store.run_id+':ada:0')['max_input_tokens']==20000
        history=runtime.verify_history(ledger)
        plan_after=digest(ledger.plan)
        original_before_requests=before['historical_tables']['requests']['sha256']
        assert runtime.snapshot(ledger)['historical_tables']['requests']['sha256']==original_before_requests
    # Reopen the copied ledger and its unsent new journal with the real CLI.
    reopened=entry.preflight(args.root,stage,freeze,runs)
    with closing(entry.ReadOnlyLedger(args.stage)) as original:
        assert runtime.snapshot(original)==before
    result={'status':'PASS_ORIGINAL_LEDGER_COPY_ONLY','model_api_calls':0,
        'original_unchanged':True,'original_fingerprint':before['ledger_fingerprint'],
        'prepared':prepared,'reopened':reopened,'future':future,
        'accounted_micros':state['accounted_micros'],'worst_total_micros':40486124,
        'history_chain':history,'new_plan_sha256':plan_after,
        'qualification_admission_checked':True,'semantic_pass':False}
    (args.output/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':
    def deny(*a,**k):raise AssertionError('offline_network_forbidden')
    with patch.object(socket.socket,'connect',deny):main()
