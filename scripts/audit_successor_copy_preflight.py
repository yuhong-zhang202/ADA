"""Offline real-history-copy rehearsal; the original ledger/journals are read-only.

Writes only under a fresh /private/tmp directory. No credential is read; transport
is forbidden before any writer is opened. A synthetic terminal checkpoint in the
copy tests sealing only and is never business evidence or original-run state.
"""
from pathlib import Path
import argparse,json,sqlite3,tempfile
from ada import cli_gate_a_priority as e
from ada.adapters.catalog import digest
from ada.state import priority_delivery_runtime as r, priority_delivery_budget as p
from ada.state.readiness_store import ReadinessStore
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
parser.add_argument('--stage',type=Path,required=True)
parser.add_argument('--runs',type=Path,required=True)
parser.add_argument('--previous-freeze',type=Path,required=True)
args=parser.parse_args()
ROOT=args.root.resolve();STAGE=args.stage;RUNS=args.runs;OLD=args.previous_freeze
TEMP=Path(tempfile.mkdtemp(prefix='ada-audit-successor-copy-',dir='/private/tmp'))
def backup(src,dst):
 dst.parent.mkdir(parents=True,exist_ok=True)
 if any(p.is_symlink() for p in (src,*src.parents)):raise ValueError('copy_source_symlink')
 old=sqlite3.connect(src.resolve().as_uri()+'?mode=ro',uri=True);new=sqlite3.connect(dst)
 try:old.backup(new)
 finally:new.close();old.close()
reader=e.ReadOnlyLedger(STAGE);original=r.snapshot(reader);reader.close()
backup(STAGE/'gate-a-issue30.sqlite',TEMP/'stage/gate-a-issue30.sqlite')
for item in RUNS.iterdir():
 if (item/'state.sqlite').is_file():
  backup(item/'state.sqlite',TEMP/'runs'/item.name/'state.sqlite')
  (TEMP/'runs'/item.name/'run.lock').touch()
freeze=TEMP/'freeze.json'
prepared=e.prepare_audit_successor(ROOT,TEMP/'stage',freeze,OLD,TEMP/'runs')
reader=e.ReadOnlyLedger(TEMP/'stage');before=r.snapshot(reader);reader.close()
preflight=e.preflight(ROOT,TEMP/'stage',freeze,TEMP/'runs')
reader=e.ReadOnlyLedger(TEMP/'stage');assert r.snapshot(reader)==before;reader.close()
def forbidden(*args,**kwargs):raise AssertionError('NETWORK_FORBIDDEN')
e.HTTPSJSONTransport.post=forbidden
with e.session(ROOT,TEMP/'stage',freeze,TEMP/'runs',execute=True,mutate=True) as (ledger,f,contexts):
 assert ledger.usage()==(405,2193086,1213047,22478572)
 future=p.future_reservation(ledger.plan['priority_policy'],r.records(ledger))
 assert future['protected_micros']==16888896 and future['protected_requests']==44
 assert ledger.plan['limits']['stage']['calls']==449 and ledger.plan['max_runs']==58
 assert len(r.retired_run_ids(ledger))==8
 old='f4b3ba5dbd23460ba811bef178333cb5'
 for request in [old+':ada:4',old+':ada:3:contract:1']:
  try:r._slot(ledger,old,request,'ada')
  except ValueError as exc:assert str(exc)=='priority_audit_successor_historical_run_sealed'
  else:raise AssertionError('OLD_SLOT_NOT_SEALED')
 source,knowledge,case=e.materials(f,p.QUALIFICATION)
 manifest=e.manifest_for(ledger,f,p.QUALIFICATION,source,knowledge,case)
 assert manifest['audit_policy']=='action-audit-v2'
 store=ReadinessStore(TEMP/'runs')
 ledger.register_run(store.run_id,manifest)
 ctx=e.bind_context(ledger,f,store,p.QUALIFICATION)
 try:
  assert ctx['model'].audit_policy=='action-audit-v2'
  try:r.register(ledger,manifest)
  except ValueError as exc:assert 'restart' in str(exc) or 'duplicate' in str(exc)
  else:raise AssertionError('SECOND_QUALIFICATION_REGISTERED')
  store.save({'manifest':manifest,'done':True,'phase':'relation_critique','stop_reason':'INCOMPLETE_MODEL_nonrepairable_contract_error'})
  try:r._slot(ledger,store.run_id,store.run_id+':ada:0','ada')
  except ValueError as exc:assert str(exc)=='priority_audit_successor_terminal_run_sealed'
  else:raise AssertionError('TERMINAL_RUN_NOT_SEALED')
 finally:store.close()
with e.session(ROOT,TEMP/'stage',freeze,TEMP/'runs') as (ledger,_,contexts):
 assert ledger.usage()[0]==405
 assert contexts[p.QUALIFICATION]['model'].audit_policy=='action-audit-v2'
 assert contexts[p.RETIRED_QUALIFICATION]['model'].audit_policy=='action-audit-v1'
 assert type(contexts[p.QUALIFICATION]['store']).__name__=='ReadOnlyReadinessStore'
 assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==before['historical_tables']['plan_amendments']['rowids'][-1]+1
with e.session(ROOT,TEMP/'stage',freeze,TEMP/'runs',execute=True,mutate=True) as (ledger,_,contexts):
 assert type(contexts[p.QUALIFICATION]['store']).__name__=='ReadinessStore'
 assert type(contexts[p.RETIRED_QUALIFICATION]['store']).__name__=='ReadOnlyReadinessStore'
 s=contexts[p.QUALIFICATION]['store'];saved=s.load();s.save(saved)
reader=e.ReadOnlyLedger(STAGE);after=r.snapshot(reader);reader.close()
assert original==after
print(json.dumps({'status':'PASS','class':'OFFLINE_REAL_LEDGER_COPY_ONLY','directory':str(TEMP),'model_api_calls':0,'original_stage_unchanged':True,'seven_historical_interfaces_compatible':7,'one_new_successor_amendment':True,'old_slots_sealed':True,'new_terminal_sealed':True,'new_qualification_unique':True,'resume_zero_send':True,'future_reservation':future,'prepared':prepared,'preflight':preflight},ensure_ascii=False))
