"""Gate A CLI: same Harness, one shared stage ledger, no connectivity probe."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from ada.adapters.catalog import CatalogSource,canonical,digest
from ada.adapters.cloud import CloudConfig,HTTPSJSONTransport
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import run,validate_candidate_seed
from ada.state.readiness_store import ReadinessStore
from ada.state.readiness_seed import load_candidate_seed
from ada.state.stage import StageLedger
from ada.state.gate_a_budget import MAX, TARIFFS, upgrade_plan
from ada.tools.readiness import ReadinessTools
from ada.tools.sandbox.runner import SandboxRunner

MODEL='qwen3.7-plus-2026-05-26'
REPO='yuhong-zhang202/ADA'
# Reviewed environment-v4 for Issue #30. Self-authored manifests alone cannot
# authorize different business rules, actor scopes, data or acceptance criteria.
APPROVED_ENVIRONMENT='63fe9e320e97d1b87202b921f632be823c2d32fb58926bbde676abdc8d68671e'
# Issue #30 authorizes deep shipping-data validation, not monitoring/coordination.
# This is a public scope boundary, not a requirement field list or evaluator answer.
APPROVED_VALIDATION_SCOPE={'deep_clause_ids':['S1','S2'],'authority':'Issue #30 sections 2-3'}
APPROVED_COMPONENTS={
 'specification':'0e9baddb29bd5e1a5e4d0edc06f1b5d76df237b43f29f222ffd3655f77da9c38',
 'rules':'fb230c017e1ea9c8ba24cb8073f29c29b8fc094e9e136de0028644713d5bda00',
 'conditions':'46ba51a1d8b1302fe5ab261eaf509ced167f0c65f5a2122f31dd7ccce3963986'}
BASE_PLAN={
 'version':'gate-a-stage-plan-v1','issue':30,'budget_cny':'10.00','max_runs':3,
 'model':MODEL,'max_input_bytes':23000,'max_input_tokens':24576,
 'max_completion_tokens':8192,'thinking_budget':2048,'output_reservation_tokens':8202,
 'timeout_seconds':30,'transport_retries':0,'format_repairs':0,'gate_corrections':1,
 'max_proposals_per_run':22,'max_owner_calls_per_run':2,'max_tool_calls_per_run':40,
 'max_sandbox_attempts_per_run':1,'input_price_cny_per_million':'2.00','output_price_cny_per_million':'8.00',
 'price_checked_date':'2026-10-20','price_url':'https://help.aliyun.com/zh/model-studio/model-pricing',
 'limits':{
   'stage':{'calls':72,'input_tokens':1769472,'output_tokens':590544,'cost_micros':10000000},
   'run':{'calls':24,'input_tokens':589824,'output_tokens':196848,'cost_micros':3330000},
   'requirement':{'calls':24,'input_tokens':589824,'output_tokens':196848,'cost_micros':3330000}},
 'max_reservation_per_call_micros':114768,'all_72_reservations_micros':8263296,
 'boundary':'Estimates without discounts; no unknown billing retries; no production qualification.'}


CONTINUATION_COMMENT=6372143497
CONTINUATION_HASH='03ae2bb27f99b37f6caace4287f1a6b333d430c41b929d3de5903ae43a29a172'
CONTINUATION_RECORDS={6370751212:'148b764f9f9bc875c0e32048164d9498689a63f04a6bda1c8656e708e9a54875',6368824557:'eb2359f624231fbd93b01513a4130530ef1cdc5519e4f57eb781888e453b8f77',6368524048:'d48baccac004869b6ec6784341b18222b14ab8a846f800277bbea7a8111e69bb',6367877438:'d8306697fee8d5771641a620b6fc20b2841cb186d8347aff0eb36594df626360',6366695438:'61d40c591d60672ea1f7b1ce961dda3289227af9a8211b1a65c0deb1b670daad',6366259310:'bac14c1034a26f75d892c0ff09e0b3b9f5ff796dcc385bc675dac11ad34d12ae',6365822501:'0220183521b5e53fc5254b1917615d7b5072567915be59ee334c1e733794aedf',6365535731:'c991eeb9600f3f64dcad3cf98899dc4f963bd4d9bcbc0c4450296e82629dba06',6365255849:'5ac0bc1dc6ab51e84427582fbc2202478366ab4b265895784a92bb427fcc00cf',6364430595:'74d2516d31ce1f05a7e91657140e2bb9d681f41260267cf0520a21c7659453cc',6363652691:'7e948a18a109c415219bc061e7e7c4808fc673a3e9f64bade53dbb1c6b509a66',6363231616:'910949acd1a6c77fc6dfc32de364b3a767c02beae7989dd19307117dd8fe2b4e',6362690134:'6e66ce7013ba640148136d9aaaf9ae8d1ef4d76c08e22ec5f78c231312ed08c3',6349505432:'b04c6855f446069e59947a1cfe21690536efaefe2dfdf11914062b3afaec2a8a',6350128638:'560f576e28fb9210ebe8c62b32a1bcee055ebfa44b109320a8da76c6359244e9',6350255273:'3b1bb4d4d2c47a7faf1c762a0682d239414f70fd227bf49536aff313524e4800',6350915251:'1764c7214017326a8937f3eab0470041276c12d4cbe94d7697b6c9ff5ab05e07',6351600724:'e856cca748727c8048f26a1fa9d7772a9470f13ce8153f80477286358107365e',6352053934:'49d27c8089ccb30b2ca1cbde78d7022cc01d0e3c9a489fa43c714e7bd1069a20',6352398983:'c694f85f132a66b13a9483593aeb60aadd956f0fff490e04a3bd77962e89ca15',CONTINUATION_COMMENT:CONTINUATION_HASH}
PLAN_V2=dict(BASE_PLAN, version='gate-a-stage-plan-v2', max_runs=6,
          timeout_seconds=180, price_checked_date='2026-10-22',
          unknown_billing_policy='retain_reservation_and_continue',
          boundary='Unknown charges retain full reservation; no production qualification.')

PLAN=json.loads(json.dumps(PLAN_V2))
PLAN.update(version='gate-a-stage-plan-v3',max_runs=8,max_input_bytes=32768,max_input_tokens=34000,
            max_reservation_per_call_micros=133616,all_72_reservations_micros=9620352)
for scope in PLAN['limits']:
    PLAN['limits'][scope]['input_tokens']=PLAN['limits'][scope]['calls']*PLAN['max_input_tokens']
PLAN_V3=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v4',format_repairs=1)
PLAN_V4=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v5',max_runs=9)
PLAN_V5=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v6',max_runs=10,
            boundary='Historical usage retained; remaining calls fully reserved within CNY 10; no production qualification.')
PLAN['limits']['stage'].update(calls=84,input_tokens=84*34000,output_tokens=84*8202)
PLAN.pop('all_72_reservations_micros')
PLAN['all_call_reservations_micros']=84*133616  # Diagnostic only; past calls are already accounted.
PLAN_V6=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v7',max_runs=11)
PLAN['limits']['stage'].update(calls=103,input_tokens=103*34000,output_tokens=103*8202)
PLAN['all_call_reservations_micros']=103*133616
PLAN_V7=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v8',max_runs=12)
PLAN['limits']['stage'].update(calls=118,input_tokens=118*34000,output_tokens=118*8202)
PLAN['all_call_reservations_micros']=118*133616
PLAN_V8=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v9',max_runs=13)
PLAN['limits']['stage'].update(calls=137,input_tokens=137*34000,output_tokens=137*8202)
PLAN['all_call_reservations_micros']=137*133616
PLAN_V9=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v10',max_runs=14,max_input_bytes=60000,max_input_tokens=65536,
            max_reservation_per_call_micros=196688)
PLAN['limits']['stage'].update(calls=156,output_tokens=156*8202)
for limits in PLAN['limits'].values(): limits['input_tokens']=limits['calls']*65536
PLAN['all_call_reservations_micros']=156*196688
PLAN_V10=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v11',max_runs=15,max_proposals_per_run=23)
PLAN['limits']['stage'].update(calls=179,input_tokens=179*65536,output_tokens=179*8202)
PLAN['all_call_reservations_micros']=179*196688
PLAN_V11=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v12',max_runs=16)
PLAN['limits']['stage'].update(calls=202,input_tokens=202*65536,output_tokens=202*8202)
PLAN['all_call_reservations_micros']=202*196688
PLAN_V12=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v13',max_runs=17,max_proposals_per_run=21)
PLAN['limits']['stage'].update(calls=216,input_tokens=216*65536,output_tokens=216*8202)
PLAN['all_call_reservations_micros']=216*196688
PLAN_V13=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v14',max_runs=18)
PLAN['limits']['stage'].update(calls=219,input_tokens=219*65536,output_tokens=219*8202)
PLAN['all_call_reservations_micros']=219*196688
PLAN_V14=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v15',max_runs=19,max_proposals_per_run=19)
PLAN['limits']['stage'].update(calls=224,input_tokens=224*65536,output_tokens=224*8202)
PLAN['all_call_reservations_micros']=224*196688
PLAN_V15=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v16',max_runs=20)
PLAN['limits']['stage'].update(calls=229,input_tokens=229*65536,output_tokens=229*8202)
PLAN['all_call_reservations_micros']=229*196688
PLAN_V16=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v17',max_runs=21,max_input_tokens=61440,max_reservation_per_call_micros=188496)
PLAN['limits']['stage'].update(calls=233,output_tokens=233*8202)
for limits in PLAN['limits'].values():limits['input_tokens']=limits['calls']*61440
PLAN['all_call_reservations_micros']=233*188496
PLAN_V17=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v18',max_runs=22,max_proposals_per_run=29,
    reservation_policy='per_request_stage_cap',price_checked_date='2026-10-23',
    boundary='One finite continuation; every request fully reserved under the unchanged shared CNY 10 cap. Call count is a maximum, not funding assurance.')
for scope,limits in PLAN['limits'].items():
    calls=264 if scope=='stage' else 32
    limits.update(calls=calls,input_tokens=calls*61440,output_tokens=calls*8202)
PLAN['all_call_reservations_micros']=264*188496  # Diagnostic, not available budget.
PLAN_V18=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v19',max_runs=23)
PLAN['limits']['stage'].update(calls=274,input_tokens=274*61440,output_tokens=274*8202)
PLAN['all_call_reservations_micros']=274*188496
PLAN_V19=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v20',max_runs=24)
PLAN['limits']['stage'].update(calls=276,input_tokens=276*61440,output_tokens=276*8202)
PLAN['all_call_reservations_micros']=276*188496
PLAN_V20=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v21',max_runs=25,max_proposals_per_run=14)
PLAN['limits']['stage'].update(calls=286,input_tokens=286*61440,output_tokens=286*8202)
PLAN['all_call_reservations_micros']=286*188496
PLAN_V21=json.loads(json.dumps(PLAN))
PLAN.update(version='gate-a-stage-plan-v22',max_runs=26)
PLAN['limits']['stage'].update(calls=293,input_tokens=293*61440,output_tokens=293*8202)
PLAN['all_call_reservations_micros']=293*188496
PLAN_V22=json.loads(json.dumps(PLAN))
PLAN=upgrade_plan(PLAN_V22)
CONTINUATION_RECORDS[6371356885]='104215ead3c8ecb52a90f4a52af4e0b10450483428d7d58925e3da8ed1a21583'





def authorization_json(path,unavailable):
    """At most two read-only attempts for transient GitHub transport failures.

    Never retry denials, malformed records or changed authorization. This runs
    before model reservation and does not send a model request.
    """
    env={k:v for k,v in os.environ.items() if k not in {'DASHSCOPE_API_KEY','DASHSCOPE_BASE_URL'}}
    transient=('HTTP 502','HTTP 503','HTTP 504','TLS handshake timeout',
               'connection reset','connection refused','connection timed out',
               'i/o timeout','no such host','temporary failure in name resolution')
    for attempt in range(2):
        try:
            p=subprocess.run(['gh','api',path],capture_output=True,text=True,timeout=20,env=env)
        except subprocess.TimeoutExpired:
            if attempt==0: continue
            raise ValueError(unavailable) from None
        if p.returncode==0:
            try: value=json.loads(p.stdout)
            except (ValueError,TypeError): raise ValueError(unavailable) from None
            if not isinstance(value,dict): raise ValueError(unavailable)
            return value
        if attempt==0 and any(label in getattr(p,'stderr','') for label in transient): continue
        raise ValueError(unavailable)


def continuation_authorization(expected=None):
    comment=CONTINUATION_COMMENT
    if expected:
        matches=[n for n,h in CONTINUATION_RECORDS.items() if expected=={'url':f'https://github.com/{REPO}/issues/30#issuecomment-{n}','body_sha256':h}]
        if len(matches)!=1: raise ValueError('continuation_authorization_changed')
        comment=matches[0]
    expected_hash=CONTINUATION_RECORDS[comment]
    item=authorization_json(f'repos/{REPO}/issues/comments/{comment}','continuation_authorization_unavailable')
    if (item.get('user',{}).get('login')!='yuhong-zhang202' or
        item.get('issue_url')!=f'https://api.github.com/repos/{REPO}/issues/30' or
        hashlib.sha256(item.get('body','').encode()).hexdigest()!=expected_hash):
        raise ValueError('continuation_authorization_changed')
    return {'url':item['html_url'],'body_sha256':expected_hash}


def amend_main(argv):
    p=argparse.ArgumentParser(description='Audited owner-authorized plan revision; no model calls.')
    p.add_argument('--apply',action='store_true')
    args=p.parse_args(argv)
    authenticated_authorization(); evidence=continuation_authorization()
    directory=shared_stage(project_root())
    # Do not create/reset a ledger to migrate. Existing v1 must be present.
    current=existing_plan(directory)
    ledger=StageLedger(directory,current)
    try:
        if args.apply and current!=PLAN:
            ledger.amend_plan(PLAN,evidence)
        print(json.dumps({'applied':args.apply,'plan':ledger.plan['version'],
                          'stage_usage':ledger.usage(),'model_api_calls':0}))
    finally: ledger.close()


def existing_plan(directory):
    import sqlite3
    path=directory/'gate-a-issue30.sqlite'
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError('existing_stage_required')
    db=sqlite3.connect(f'file:{path}?mode=ro',uri=True)
    try: current=json.loads(db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0])
    finally: db.close()
    if current not in (BASE_PLAN,PLAN_V2,PLAN_V3,PLAN_V4,PLAN_V5,PLAN_V6,PLAN_V7,PLAN_V8,PLAN_V9,PLAN_V10,PLAN_V11,PLAN_V12,PLAN_V13,PLAN_V14,PLAN_V15,PLAN_V16,PLAN_V17,PLAN_V18,PLAN_V19,PLAN_V20,PLAN_V21,PLAN_V22,PLAN): raise ValueError('unsupported_plan_revision')
    return current


def git(root,*args):
    return subprocess.check_output(['git',*args],cwd=root,text=True).strip()


def project_root():
    return Path(__file__).resolve().parents[2]


def shared_stage(root):
    common=Path(git(root,'rev-parse','--git-common-dir'))
    if not common.is_absolute(): common=root/common
    return common.resolve().parent/'.local'/'gate-a-stage-issue30'


def authenticated_authorization(expected=None):
    # Use the fixed authenticated GitHub channel, never a caller-provided receipt.
    item=authorization_json(f'repos/{REPO}/issues/30','github_authorization_unavailable')
    body=item.get('body','')
    if (item.get('number')!=30 or item.get('user',{}).get('login')!='yuhong-zhang202' or
        item.get('state')!='open' or item.get('html_url')!=f'https://github.com/{REPO}/issues/30' or
        '本阶段合计人民币 ¥10 的模型 API 预算' not in body or MODEL not in body):
        raise ValueError('issue_authorization_unverified')
    receipt={'issue_url':item['html_url'],'author':item['user']['login'],'body_sha256':hashlib.sha256(body.encode()).hexdigest()}
    if expected and 'continuation' not in expected:
        if receipt!=expected: raise ValueError('issue_authorization_changed')
        return receipt
    receipt['continuation']=continuation_authorization(expected.get('continuation') if expected else None)
    if expected and receipt!=expected: raise ValueError('issue_authorization_changed')
    return receipt


def cloud_config(model_id=MODEL):
    from urllib.parse import urlparse
    base=os.environ.get('DASHSCOPE_BASE_URL','').rstrip('/')
    p=urlparse(base)
    if (p.scheme!='https' or p.hostname!='ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com' or
        p.path!='/compatible-mode/v1' or p.username or p.password or p.port or p.query or p.fragment):
        raise ValueError('approved_beijing_endpoint_missing_or_changed')
    if model_id not in TARIFFS: raise ValueError('model_not_authorized')
    tariff=TARIFFS[model_id]
    return CloudConfig(PLAN['version'],'openai_compatible',model_id,base+'/chat/completions',
        'env:DASHSCOPE_API_KEY','readiness_projection_v1',PLAN['timeout_seconds'],PLAN['max_input_bytes'],PLAN['max_input_tokens'],8192,0.6,0,tariff['input_price_micros_per_million'],tariff['output_price_micros_per_million'],
        (('enable_thinking',True),('preserve_thinking',False),('thinking_budget',2048),('seed',1729)))


def runner(directory):
    socket=Path.home()/'.colima'/'ada'/'docker.sock'
    if not socket.is_socket() or socket.resolve()!=socket:
        raise ValueError('ada_docker_socket_required')
    env={k:v for k,v in os.environ.items() if k in {'PATH','HOME','USER','LANG','TMPDIR'}}
    env['DOCKER_HOST']='unix://'+str(socket)
    return SandboxRunner(directory,docker=shutil.which('docker') or 'docker',timeout_seconds=20,environment=env)


def code_manifest(root,source):
    check_approved_environment(source)
    if git(root,'status','--porcelain'): raise ValueError('formal_run_requires_committed_clean_code')
    paths=[p for group in ('src/ada','testbed/manufacturing') for p in (root/group).rglob('*.py')]
    paths += [root/'pyproject.toml',root/'uv.lock']
    return {'commit':git(root,'rev-parse','HEAD'),'code':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
            'source_manifest':source.manifest,'plan':PLAN,'plan_sha256':digest(PLAN),
            'validation_scope':APPROVED_VALIDATION_SCOPE,'requirement_draft_review':False,'clause_drafting':True,
            'candidate_continuation_required':True,
            'candidate_revalidate_before_review':True,'independent_acceptance_required':True,
            'requirement_analysis':True,'requirement_traceability':True,'clause_requirement_review':True,'condition_review_mode':'counterexample_host_disposition_v2','analysis_reference_mode':'field_pointer_v2','execute_approved_plan':True,
            'conditions_sha256':digest(source.conditions),'specification_sha256':digest(source.specification)}

def check_approved_environment(source):
    source.check_unchanged()
    if (source.version!=APPROVED_ENVIRONMENT or
        any(digest(getattr(source,k))!=v for k,v in APPROVED_COMPONENTS.items())):
        raise ValueError('environment_not_approved_for_issue30')


def reconcile_main(argv):
    p=argparse.ArgumentParser(description='Operator-only billing reconciliation; no model request.')
    p.add_argument('--record',type=Path,required=True,help='Normalized verified billing record JSON')
    p.add_argument('--provider-evidence',type=Path,required=True,help='Locally retained provider export, never uploaded')
    p.add_argument('--apply',action='store_true',help='Apply the verified operator record to the shared ledger')
    args=p.parse_args(argv)
    for path in (args.record,args.provider_evidence):
        if path.is_symlink() or not path.is_file() or path.stat().st_size>1048576:
            raise ValueError('unsafe_reconciliation_record')
    record=json.loads(args.record.read_bytes())
    if not isinstance(record,dict) or set(record)!={'request_id','usage','charged_cost_micros','evidence'}:
        raise ValueError('reconciliation_record_contract')
    if hashlib.sha256(args.provider_evidence.read_bytes()).hexdigest()!=record['evidence'].get('record_sha256'):
        raise ValueError('provider_evidence_hash_mismatch')
    directory=shared_stage(project_root())
    ledger=StageLedger(directory,existing_plan(directory))
    try:
        request=ledger.request(record['request_id'])
        if not request: raise ValueError('request_missing')
        manifest=json.loads(ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(request['run_id'],)).fetchone()[0])
        authenticated_authorization(manifest['authorization'])
        if args.apply:
            ledger.reconcile(record['request_id'],record['usage'],record['charged_cost_micros'],record['evidence'])
        print(json.dumps({'applied':args.apply,'request_id':record['request_id'],
                          'status':ledger.request(record['request_id'])['status'],
                          'stage_usage':ledger.usage(),'model_api_calls':0}))
    finally: ledger.close()


def save_report(directory,result):
    # Preserve every report version, and publish the current view atomically.
    directory=Path(directory)
    payload=json.dumps(result,ensure_ascii=False,indent=2)
    snapshot=directory/('report-'+digest(result)+'.json')
    if snapshot.is_symlink(): raise ValueError('unsafe_report')
    if not snapshot.exists():
        with snapshot.open('x') as f: f.write(payload)
    from uuid import uuid4
    temporary=directory/('report.'+uuid4().hex+'.next')
    with temporary.open('x') as f: f.write(payload)
    temporary.replace(directory/'report.json')


def candidate_continuation(args,source,ledger,manifest):
    """Use the registered manifest for resume identity, never caller-supplied lineage."""
    parent=args.continue_candidates
    registered=None
    if args.resume:
        if not re.fullmatch(r'[a-f0-9]{32}',args.resume): raise ValueError('unsafe_run_id')
        row=ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(args.resume,)).fetchone()
        if row is None: raise ValueError('resume_run_not_registered')
        registered=json.loads(row[0])
        if registered.get('candidate_lineage'):
            parent=registered['candidate_lineage']['parent_run_id']
    seed=None
    if parent is not None:
        if not isinstance(parent,str) or not re.fullmatch(r'[a-f0-9]{32}',parent):
            raise ValueError('unsafe_candidate_parent_id')
        seed=load_candidate_seed(args.runs/parent,source,ledger,validation_scope=APPROVED_VALIDATION_SCOPE)
        manifest['candidate_lineage']=seed['lineage']
        validate_candidate_seed(seed,manifest,source)
    if manifest.get('candidate_continuation_required') and seed is None:
        raise ValueError('candidate_continuation_required_for_window')
    if registered is not None and canonical(registered)!=canonical(manifest):
        raise ValueError('resume_version_changed')
    return seed


def main(argv=None):
    if argv and argv[0]=='priority':
        from ada.cli_gate_a_priority import main as priority_main
        return priority_main(argv[1:])
    if argv and argv[0]=='recovery-run':
        from ada.cli_gate_a_recovery_run import main as recovery_run
        return recovery_run(argv[1:])
    if argv and argv[0]=='recovery-review':
        from ada.cli_gate_a_recovery import main as recovery_main
        return recovery_main(argv[1:])
    if argv and argv[0]=='review':
        from ada.cli_gate_a_review import main as review_main
        return review_main(argv[1:])
    if argv and argv[0]=='amend-plan':
        return amend_main(argv[1:])
    if argv and argv[0]=='reconcile':
        return reconcile_main(argv[1:])
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--runs',type=Path,default=Path('.local/gate-a/runs'))
    p.add_argument('--model',choices=['plus','max'],default='plus')
    p.add_argument('--budget-window',choices=['plus_validation','continuation','final_repair'],default='plus_validation')
    p.add_argument('--selection-record',type=Path,help='Host-only operator diagnostic; never sent to the business model')
    p.add_argument('--selection-evidence',type=Path,help='Actual review/regression evidence whose bytes match the selection record')
    p.add_argument('--knowledge-corpus',type=Path,help='Explicit curated knowledge-corpus-v1 JSON, never a directory scan')
    p.add_argument('--knowledge-grants',type=Path,help='Separate host grants; local read is not cloud permission')
    p.add_argument('--knowledge-enterprise',help='Exact enterprise scope of the curated documents')
    p.add_argument('--knowledge-max-calls',type=int,default=8,help='Shared search/read/check bound, within existing total calls (1..16)')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--resume')
    mode.add_argument('--continue-candidates',metavar='PARENT_RUN_ID',
                      help='New run from verified parent candidates; no approval or acceptance inherited')
    p.add_argument('--recovery-review',action='store_true',help='Enable owner-approved host-reviewed recovery; does not grant a paid window')
    p.add_argument('--execute',action='store_true',help='Run the authorized paid E2E; omission is zero-call preflight')
    args=p.parse_args(argv)
    root=project_root(); source=CatalogSource(args.environment)
    check_approved_environment(source)
    cfg=cloud_config(MAX if args.model=='max' else MODEL); auth=authenticated_authorization()
    manifest=code_manifest(root,source); manifest['authorization']=auth
    if args.recovery_review:
        from ada.state.readiness_recovery import VERSION as RECOVERY_VERSION
        manifest['recovery_review']=RECOVERY_VERSION
        manifest['independent_acceptance_required']=True
    knowledge=None
    if any((args.knowledge_corpus,args.knowledge_grants,args.knowledge_enterprise)):
        if not all((args.knowledge_corpus,args.knowledge_grants,args.knowledge_enterprise)) or not 1<=args.knowledge_max_calls<=16:
            raise ValueError('knowledge_configuration_incomplete')
        from ada.adapters.knowledge import KnowledgeCatalog
        knowledge=KnowledgeCatalog(args.knowledge_corpus,args.knowledge_grants,role='ada',
            enterprise=args.knowledge_enterprise,as_of=source.manifest['as_of'][:10])
        manifest['knowledge']={'session':knowledge.identity,'max_calls':args.knowledge_max_calls}
    from dataclasses import asdict
    manifest['model_config']=asdict(cfg)
    manifest['budget_window']=args.budget_window
    if args.selection_record or args.selection_evidence:
        if not args.selection_record or not args.selection_evidence:
            raise ValueError('model_selection_evidence_required')
        for path in (args.selection_record,args.selection_evidence):
            if path.is_symlink() or not path.is_file() or path.stat().st_size>1048576:
                raise ValueError('unsafe_model_selection_record')
        selection=json.loads(args.selection_record.read_bytes())
        if not isinstance(selection,dict) or selection.get('evidence_sha256')!=hashlib.sha256(args.selection_evidence.read_bytes()).hexdigest():
            raise ValueError('model_selection_evidence_hash_mismatch')
        manifest['model_selection']=selection
    # Immutable plan shared by all worktrees; preflight itself spends zero.
    ledger=StageLedger(shared_stage(root),PLAN)
    try:
        ledger._run_model(manifest)  # Fail zero-call preflight on unapproved selection.
        seed=candidate_continuation(args,source,ledger,manifest)
        if not args.execute:
            print(json.dumps({'preflight':'PASS','model_api_calls':0,'stage_usage':ledger.usage(),
                              'plan_sha256':digest(PLAN),'manifest':manifest},ensure_ascii=False,indent=2))
            return
        sandbox=runner(args.runs/'sandbox')
        store=ReadinessStore(args.runs,args.resume)
        try:
            # JSON roundtrip removes tuple/list ambiguity across restarts.
            manifest=json.loads(json.dumps(manifest))
            ledger.register_run(store.run_id,manifest)
            model=StageAccountedModel(ReadinessModel(cfg,HTTPSJSONTransport()),ledger,store.run_id,
                                      lambda:authenticated_authorization(auth))
            tools=ReadinessTools(source,sandbox,model,knowledge=knowledge)
            from ada.state.readiness_review import registered_acceptance_review
            result=run(source,model,tools,store,manifest,candidate_seed=seed,
                       acceptance_review=registered_acceptance_review)
            result['cost_estimate_and_reserved_usage']=ledger.usage()
            save_report(store.directory,result)
            print(json.dumps(result,ensure_ascii=False,indent=2))
        finally: store.close()
    finally: ledger.close()
