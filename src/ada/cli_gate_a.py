"""Gate A CLI: same Harness, one shared stage ledger, no connectivity probe."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from ada.adapters.catalog import CatalogSource,canonical,digest
from ada.adapters.cloud import CloudConfig,HTTPSJSONTransport
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools
from ada.tools.sandbox.runner import SandboxRunner

MODEL='qwen3.7-plus-2026-05-26'
REPO='yuhong-zhang202/ADA'
PLAN={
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
    env={k:v for k,v in os.environ.items() if k not in {'DASHSCOPE_API_KEY','DASHSCOPE_BASE_URL'}}
    process=subprocess.run(['gh','api',f'repos/{REPO}/issues/30'],capture_output=True,text=True,
                           timeout=20,env=env)
    if process.returncode: raise ValueError('github_authorization_unavailable')
    item=json.loads(process.stdout)
    body=item.get('body','')
    if (item.get('number')!=30 or item.get('user',{}).get('login')!='yuhong-zhang202' or
        item.get('state')!='open' or item.get('html_url')!=f'https://github.com/{REPO}/issues/30' or
        '本阶段合计人民币 ¥10 的模型 API 预算' not in body or MODEL not in body):
        raise ValueError('issue_authorization_unverified')
    receipt={'issue_url':item['html_url'],'author':item['user']['login'],'body_sha256':hashlib.sha256(body.encode()).hexdigest()}
    if expected and receipt!=expected: raise ValueError('issue_authorization_changed')
    return receipt


def cloud_config():
    from urllib.parse import urlparse
    base=os.environ.get('DASHSCOPE_BASE_URL','').rstrip('/')
    p=urlparse(base)
    if (p.scheme!='https' or p.hostname!='ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com' or
        p.path!='/compatible-mode/v1' or p.username or p.password or p.port or p.query or p.fragment):
        raise ValueError('approved_beijing_endpoint_missing_or_changed')
    return CloudConfig(PLAN['version'],'openai_compatible',MODEL,base+'/chat/completions',
        'env:DASHSCOPE_API_KEY','readiness_projection_v1',30,23000,24576,8192,0.6,0,2000000,8000000,
        (('enable_thinking',True),('preserve_thinking',False),('thinking_budget',2048),('seed',1729)))


def runner(directory):
    socket=Path.home()/'.colima'/'ada'/'docker.sock'
    if not socket.is_socket() or socket.resolve()!=socket:
        raise ValueError('ada_docker_socket_required')
    env={k:v for k,v in os.environ.items() if k in {'PATH','HOME','USER','LANG','TMPDIR'}}
    env['DOCKER_HOST']='unix://'+str(socket)
    return SandboxRunner(directory,docker=shutil.which('docker') or 'docker',timeout_seconds=20,environment=env)


def code_manifest(root,source):
    if git(root,'status','--porcelain'): raise ValueError('formal_run_requires_committed_clean_code')
    paths=[p for group in ('src/ada','testbed/manufacturing') for p in (root/group).rglob('*.py')]
    paths += [root/'pyproject.toml',root/'uv.lock']
    return {'commit':git(root,'rev-parse','HEAD'),'code':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
            'source_manifest':source.manifest,'plan':PLAN,'plan_sha256':digest(PLAN),
            'conditions_sha256':digest(source.conditions),'specification_sha256':digest(source.specification)}


def save_report(directory,result):
    # Preserve every report version, and publish the current view atomically.
    directory=Path(directory)
    payload=json.dumps(result,ensure_ascii=False,indent=2)
    snapshot=directory/('report-'+digest(result)+'.json')
    if snapshot.is_symlink(): raise ValueError('unsafe_report')
    if not snapshot.exists():
        with snapshot.open('x') as f: f.write(payload)
    temporary=directory/'report.next'
    with temporary.open('x') as f: f.write(payload)
    temporary.replace(directory/'report.json')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--runs',type=Path,default=Path('.local/gate-a/runs'))
    p.add_argument('--resume')
    p.add_argument('--execute',action='store_true',help='Run the authorized paid E2E; omission is zero-call preflight')
    args=p.parse_args(argv)
    root=project_root(); source=CatalogSource(args.environment)
    cfg=cloud_config(); auth=authenticated_authorization()
    manifest=code_manifest(root,source); manifest['authorization']=auth
    from dataclasses import asdict
    manifest['model_config']=asdict(cfg)
    # Immutable plan shared by all worktrees; preflight itself spends zero.
    ledger=StageLedger(shared_stage(root),PLAN)
    try:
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
            tools=ReadinessTools(source,sandbox,model)
            result=run(source,model,tools,store,manifest)
            result['cost_estimate_and_reserved_usage']=ledger.usage()
            save_report(store.directory,result)
            print(json.dumps(result,ensure_ascii=False,indent=2))
        finally: store.close()
    finally: ledger.close()
