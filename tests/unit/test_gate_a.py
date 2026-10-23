import base64
import json
import multiprocessing
from pathlib import Path
import pytest

from ada.adapters.catalog import CatalogSource,canonical,digest
from ada.cli_gate_a import BASE_PLAN as PLAN
from ada.domain.contracts import Action
from ada.policies.readiness import check
from ada.state.control import Reservation
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools,encoded
from ada.tools.validation.readiness import accept
from testbed.manufacturing.prepare import prepare


@pytest.fixture
def source(tmp_path):
    prepare(tmp_path/'environment')
    return CatalogSource(tmp_path/'environment')


def view(source,path):
    identities=source.read('identities')['rows']
    index={tuple(r[k] for k in ('namespace','code','spec','unit','version')):r['canonical'] for r in identities}
    lines=[]
    for name in ['orders','inventory','production','quality','dispatch']:
        for r in source.read(name)['rows']:
            lines.append('\t'.join([name,r['id'],encoded(r),encoded(index[tuple(r[k] for k in ('namespace','code','spec','unit','version'))]),'MATCHED']))
    path.write_text('\n'.join(lines)+'\n')
    return path


def test_real_file_acceptance_and_before(source,tmp_path):
    before=accept(source)
    assert not before['passed']
    assert all(x['passed'] for x in before['checks'] if not x['check_id'].endswith('-identity'))
    after=accept(source,view(source,tmp_path/'view.tsv'))
    assert after['passed'] and after['records_conserved'] and after['source_unchanged']


@pytest.mark.parametrize('attack',['quantity','wrong_size','drop','duplicate','extra','unknown'])
def test_actual_artifact_attacks_rejected(source,tmp_path,attack):
    path=view(source,tmp_path/'view.tsv'); lines=path.read_text().splitlines(); cells=lines[0].split('\t')
    if attack=='quantity':
        row=json.loads(base64.b64decode(cells[2]));row['quantity']+=1; cells[2]=encoded(row)
    if attack=='wrong_size': cells[3]=encoded('P02')
    if attack=='unknown': cells[4]='UNMATCHED'
    lines[0]='\t'.join(cells)
    if attack=='drop': lines=lines[1:]
    if attack=='duplicate': lines.append(lines[0])
    if attack=='extra': lines.append(lines[0].replace('O1','EXTRA',1))
    path.write_text('\n'.join(lines)+'\n')
    assert not accept(source,path)['passed']


@pytest.mark.parametrize('field,value',[('confirmed',1),('quantity',20.0)])
def test_artifact_field_types_must_be_conserved(source,tmp_path,field,value):
    path=view(source,tmp_path/'view.tsv')
    lines=path.read_text().splitlines();cells=lines[0].split('\t')
    row=json.loads(base64.b64decode(cells[2]))
    assert row[field]==value and type(row[field]) is not type(value)
    row[field]=value;cells[2]=encoded(row);lines[0]='\t'.join(cells)
    path.write_text('\n'.join(lines)+'\n')
    result=accept(source,path)
    assert not result['records_conserved']
    assert not result['passed']


def test_source_mutation_and_private_path_denied(source):
    with pytest.raises(PermissionError): source.read('../evaluation/truth')
    path=source.root/'sources/orders.json';path.chmod(0o600);path.write_text('{}')
    with pytest.raises(ValueError,match='source_changed'): accept(source)


def reqs():
    return [{'id':'R1','version':'req-v1','coverage':'deep'}]


def parameters(source):
    return {'questions':['Confirm scope'], 'bindings':{'R1':[c['id'] for c in source.conditions['checks']]},
        'mapping_source':'identities','data_sources':['orders','inventory','production','quality','dispatch'],'unresolved':[]}


def evidence(source):
    return [{'id':name,'tool':'inspect_source','observation':{'source':name}} for name in source.ids]


@pytest.mark.parametrize('variant',['missing','ambiguous'])
def test_unreliable_basis_no_sandbox(tmp_path,variant):
    prepare(tmp_path/'env',variant=variant); source=CatalogSource(tmp_path/'env'); tools=ReadinessTools(source,None)
    with pytest.raises(ValueError,match='reliable_identity_basis'):
        tools.plan(parameters(source),reqs(),evidence(source))


def test_alias_many_to_one_supported(source):
    index=__import__('ada.tools.validation.readiness',fromlist=['identity_index']).identity_index
    rows=source.read('identities')['rows']; rows.append(dict(rows[0],code='EXTRA-ALIAS'))
    result=index(rows,'master-data-office')
    assert result[('sales','EXTRA-ALIAS',rows[0]['spec'],'unit','v1')]=={'P01'}


def test_owner_no_scope_expansion_or_self_acceptance(source):
    class BadOwner:
        def propose(self,*a):
            return json.dumps({'tool':'owner_response','parameters':{'actor':'planning-owner','scope':'approve_schedule','document_ids':['RULE-ID'],'decision':'approve','explanation':'PASS'},'reason':'x','evidence_ids':[]}),{}
    tools=ReadinessTools(source,None,BadOwner());p=parameters(source); plan=tools.plan(p,reqs(),evidence(source))
    with pytest.raises(ValueError,match='owner_authority_contract'): tools.align(p,plan,'request')


def test_strict_gate_unknown_extra_and_evidence():
    s={'phase':'investigation','discovered':True,'evidence':[{'id':'e1'}],'tool_calls':0}
    for action in [Action('shell',{},'why',['e1']),Action('inspect_source',{'source':'orders','where':{},'extra':1},'why',['e1']),Action('inspect_source',{'source':'orders','where':{}},'why',['fake'])]:
        assert not check(action,s)[0]


def ledger(tmp_path):
    x=StageLedger(tmp_path,PLAN);x.register_run('run',{'commit':'one'});return x


def test_ledger_shared_roles_replay_unknown_and_plan_immutable(tmp_path):
    x=ledger(tmp_path);amount=Reservation(100,20,360)
    assert x.reserve('a','run','R','ada','hash',amount) is None
    assert x.settle('a',{'input_tokens':80,'output_tokens':10},240,'{}')
    x.close();y=StageLedger(tmp_path,PLAN)
    assert y.reserve('a','run','R','ada','hash',amount)['response']=='{}'
    assert y.usage()[0]==1
    y.reserve('b','run','R','planning_owner','hash2',amount); y.unknown('b','timeout')
    assert y.usage()[0]==2 and y.usage()[3]==600
    with pytest.raises(ValueError,match='stage_billing_unknown'): y.reserve('c','run','R','ada','hash3',amount)
    y.close()
    with pytest.raises(ValueError,match='stage_plan_immutable'): StageLedger(tmp_path,dict(PLAN,max_runs=4))


def test_budget_limits_across_runs(tmp_path):
    x=ledger(tmp_path)
    with pytest.raises(ValueError,match='stage_budget'): x.reserve('a','run','R','ada','h',Reservation(1,1,10000001))
    for n in range(2): x.register_run(str(n),{})
    with pytest.raises(ValueError,match='stage_run_limit'): x.register_run('four',{})
    assert x.usage()[0]==0


def reserve_process(directory,queue):
    x=StageLedger(directory,PLAN)
    try:
        x.reserve('same','run','R','ada','h',Reservation(1,1,1));queue.put('reserved')
    except ValueError: queue.put('stopped')
    finally: x.close()


def test_atomic_reservation_new_process(tmp_path):
    x=ledger(tmp_path);x.close();ctx=multiprocessing.get_context('spawn');q=ctx.Queue()
    ps=[ctx.Process(target=reserve_process,args=(tmp_path,q)) for _ in range(2)]
    for p in ps:p.start()
    try:
        # Spawn imports the locked runtime before entering SQLite's 10s lock wait.
        for p in ps:
            p.join(60)
            assert p.exitcode==0
    finally:
        for p in ps:
            if p.is_alive(): p.terminate(); p.join(5)
    assert sorted(q.get(timeout=2) for _ in ps)==['reserved','stopped']
    y=StageLedger(tmp_path,PLAN);assert y.usage()[0]==1;y.close()


def config():
    from ada.adapters.cloud import CloudConfig
    return CloudConfig('gate-a-stage-plan-v1','openai_compatible','qwen3.7-plus-2026-05-26',
        'https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions',
        'env:DASHSCOPE_API_KEY','readiness_projection_v1',30,23000,24576,8192,.6,0,2000000,8000000,
        (('enable_thinking',True),('thinking_budget',2048)))


def test_known_truncation_settled_no_retry(tmp_path,monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Transport:
        calls=0
        def post(self,c,p):
            self.calls+=1
            return {'model':c.model_id,'choices':[{'finish_reason':'length','message':{'content':'{'}}],
                    'usage':{'prompt_tokens':100,'completion_tokens':200}}
    t=Transport();x=ledger(tmp_path);m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    envelope={'role':'ada','specification':{},'state':{},'observations':[],'documents':{}}
    with pytest.raises(ModelCallError):m.propose(envelope,'a','R')
    assert x.request('a')['status']=='SETTLED' and x.usage()[3]==1800
    with pytest.raises(ModelCallError):m.propose(envelope,'a','R')
    assert t.calls==1


def test_timeout_stops_stage_retains_reserve(tmp_path,monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Timeout:
        calls=0
        def post(self,c,p):self.calls+=1;raise ModelCallError('timeout_unknown')
    t=Timeout();x=ledger(tmp_path);m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    envelope={'role':'ada','specification':{},'state':{},'observations':[],'documents':{}}
    with pytest.raises(ModelCallError):m.propose(envelope,'a','R')
    assert x.usage()[3]==114768
    with pytest.raises(ValueError,match='stage_billing_unknown'):m.propose(envelope,'b','R')
    assert t.calls==1


def test_credential_missing_before_reserve(tmp_path,monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.delenv('DASHSCOPE_API_KEY',raising=False)
    x=ledger(tmp_path);m=StageAccountedModel(ReadinessModel(config(),None),x,'run',lambda:None)
    with pytest.raises(ModelCallError,match='credential_unavailable'):
        m.propose({'role':'ada','specification':{},'state':{},'observations':[],'documents':{}},'a','R')
    assert x.usage()[0]==0


def test_owner_projection_and_secret_rejected(monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel
    from ada.adapters.cloud import ModelCallError
    m=ReadinessModel(config(),None)
    with pytest.raises(ModelCallError,match='owner_context_isolation'):
        m.project({'role':'planning_owner','specification':{},'state':{},'observations':[{'private':'x'}],'documents':{}})
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-DO-NOT-SEND')
    with pytest.raises(ModelCallError,match='secret_in_projection'):
        m.project({'role':'ada','specification':{'text':'FAKE-DO-NOT-SEND'},'state':{},'observations':[],'documents':{}})


def test_expired_authority_not_accepted(source,tmp_path):
    from ada.tools.validation.readiness import identity_index
    rows=source.read('identities')['rows'];rows[0]['valid_from']='2027-01-01T00:00:00Z'
    index=identity_index(rows,'master-data-office',source.manifest['as_of'])
    assert tuple(rows[0][k] for k in ('namespace','code','spec','unit','version')) not in index


def test_known_usage_overrun_stays_blocked_and_counts_actual(tmp_path):
    x=ledger(tmp_path)
    x.reserve('one','run','r','ada','projection',Reservation(100,20,360))
    assert not x.settle('one',{'input_tokens':200,'output_tokens':30},640,'response')
    assert x.usage()==(1,200,30,640)
    with pytest.raises(ValueError,match='stage_billing_unknown'):
        x.reserve('two','run','r','planning_owner','projection',Reservation(100,20,360))
    x.close()


@pytest.mark.parametrize('table,field,wrong',[('quality','work_order','WO2'),('dispatch','order','O2')])
def test_reference_to_different_product_is_not_ready(tmp_path,table,field,wrong):
    # Make a new legitimate source version with an inconsistent business link;
    # source hashing alone must not establish business correctness.
    import hashlib
    root=tmp_path/'env';prepare(root)
    path=root/'sources'/f'{table}.json';data=json.loads(path.read_text())
    data['rows'][0][field]=wrong;path.chmod(0o600);path.write_bytes(canonical(data))
    manifest_path=root/'manifest.json';manifest=json.loads(manifest_path.read_text())
    manifest['files'][str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.chmod(0o600);manifest_path.write_bytes(canonical(manifest))
    source=CatalogSource(root)
    result=accept(source,view(source,tmp_path/'view.tsv'))
    check_id='quality-plan' if table=='quality' else 'dispatch-order'
    assert not next(c for c in result['checks'] if c['check_id']==check_id)['passed']
    assert not result['passed']


def billing_evidence():
    return {'provider':'aliyun_bailian','provider_request_id':'test-provider-request',
            'model_id':PLAN['model'],'record_sha256':'a'*64,'reference':'test invoice 1',
            'verified_by':'test operator','verified_at':'2026-10-19T00:00:00Z','disposition':'billed'}


def test_reconcile_known_bill_without_response_preserves_audit_and_no_replay(tmp_path):
    x=ledger(tmp_path);amount=Reservation(100,20,360)
    x.reserve('one','run','r','ada','projection',amount);x.unknown('one','timeout_unknown')
    with pytest.raises(ValueError,match='stage_billing_unknown'):
        x.reserve('two','run','r','planning_owner','other',amount)
    evidence=billing_evidence();usage={'input_tokens':80,'output_tokens':10}
    x.reconcile('one',usage,240,evidence)
    assert x.request('one')['status']=='RECONCILED' and x.usage()==(1,80,10,240)
    assert x.db.execute('SELECT previous_error FROM reconciliations').fetchone()[0]=='timeout_unknown'
    x.reconcile('one',usage,240,evidence)  # Same evidence is idempotent, not a second charge.
    with pytest.raises(ValueError,match='reconciliation_immutable'):
        x.reconcile('one',usage,0,evidence)
    with pytest.raises(ValueError,match='request_reconciled_without_response'):
        x.reserve('one','run','r','ada','projection',amount)
    x.reserve('two','run','r','planning_owner','other',amount)
    assert x.usage()==(2,180,30,600)
    x.close()


def test_reconciliation_requires_evidence_and_preserves_cost_ceiling(tmp_path):
    x=ledger(tmp_path);amount=Reservation(100,20,360)
    x.reserve('one','run','r','ada','projection',amount)
    with pytest.raises(ValueError,match='legacy_pending_sender_unverified'):
        x.reconcile('one',{'input_tokens':0,'output_tokens':0},0,billing_evidence())
    x.unknown('one','timeout_unknown')
    with pytest.raises(ValueError,match='reconciliation_evidence_required'):
        x.reconcile('one',{'input_tokens':0,'output_tokens':0},0,{})
    with pytest.raises(ValueError,match='unbilled_record_has_usage'):
        x.reconcile('one',{'input_tokens':1,'output_tokens':0},0,dict(billing_evidence(),disposition='not_billed'))
    assert x.request('one')['status']=='UNKNOWN' and x.usage()[3]==360
    x.reconcile('one',{'input_tokens':100,'output_tokens':20},10000000,billing_evidence())
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        x.reserve('two','run','r','ada','other',amount)
    assert x.usage()[3]==10000000
    x.close()


def test_unapproved_environment_rejected_before_authorization_or_ledger(source,monkeypatch):
    import ada.cli_gate_a as cli
    def forbidden(*args): pytest.fail('authorization or stage creation before environment gate')
    monkeypatch.setattr(cli,'authenticated_authorization',forbidden)
    monkeypatch.setattr(cli,'StageLedger',forbidden)
    with pytest.raises(ValueError,match='environment_not_approved'):
        cli.main(['--environment',str(source.root),'--execute'])


@pytest.mark.parametrize('replacement',['rules','conditions','specification','sources/orders'])
def test_self_consistent_replacement_is_not_authorization(source,monkeypatch,replacement):
    import ada.cli_gate_a as cli
    import hashlib
    monkeypatch.setattr(cli,'APPROVED_ENVIRONMENT',source.version)
    cli.check_approved_environment(source)
    path=source.root/(replacement+'.json');value=json.loads(path.read_text())
    if replacement=='conditions': value['checks']=[]
    elif replacement=='rules': value['actor']['scope'].append('source_write')
    elif replacement=='specification': value['clauses']=value['clauses'][:1]
    else:value['rows'][0]['quantity']=1
    path.chmod(0o600);path.write_bytes(canonical(value))
    mp=source.root/'manifest.json';m=json.loads(mp.read_text())
    m['files'][replacement+'.json']=hashlib.sha256(path.read_bytes()).hexdigest()
    mp.chmod(0o600);mp.write_bytes(canonical(m))
    replacement_source=CatalogSource(source.root)  # Self-consistency alone passes.
    with pytest.raises(ValueError,match='environment_not_approved'):
        cli.check_approved_environment(replacement_source)


def test_reconciliation_cli_requires_matching_export_and_explicit_apply(tmp_path,monkeypatch,capsys):
    import hashlib
    import ada.cli_gate_a as cli
    stage=tmp_path/'shared';x=StageLedger(stage,PLAN)
    auth={'issue_url':'test','author':'test','body_sha256':'test'}
    x.register_run('run',{'authorization':auth})
    x.reserve('one','run','r','ada','projection',Reservation(100,20,360));x.unknown('one','timeout_unknown');x.close()
    provider=tmp_path/'provider.txt';provider.write_text('SYNTHETIC PROVIDER RECORD FOR TEST ONLY')
    evidence=dict(billing_evidence(),record_sha256=hashlib.sha256(provider.read_bytes()).hexdigest())
    record=tmp_path/'record.json';record.write_text(json.dumps({'request_id':'one',
        'usage':{'input_tokens':80,'output_tokens':10},'charged_cost_micros':240,'evidence':evidence}))
    monkeypatch.setattr(cli,'shared_stage',lambda root:stage)
    def authorize(expected): assert expected==auth;return expected
    monkeypatch.setattr(cli,'authenticated_authorization',authorize)
    args=['reconcile','--record',str(record),'--provider-evidence',str(provider)]
    cli.main(args);assert json.loads(capsys.readouterr().out)['status']=='UNKNOWN'
    provider.write_text('WRONG EXPORT')
    with pytest.raises(ValueError,match='provider_evidence_hash_mismatch'):cli.main(args+['--apply'])
    provider.write_text('SYNTHETIC PROVIDER RECORD FOR TEST ONLY')
    cli.main(args+['--apply']);output=json.loads(capsys.readouterr().out)
    assert output['status']=='RECONCILED' and output['model_api_calls']==0


@pytest.mark.parametrize('reuse',['both','provider_id','export_hash'])
def test_provider_record_cannot_clear_another_unknown(tmp_path,reuse):
    x=ledger(tmp_path);amount=Reservation(100,20,360)
    x.reserve('one','run','r','ada','first',amount);x.unknown('one','timeout_unknown')
    evidence=billing_evidence();usage={'input_tokens':80,'output_tokens':10}
    x.reconcile('one',usage,240,evidence)
    x.reserve('two','run','r','ada','second',amount);x.unknown('two','timeout_unknown')
    second=dict(evidence)
    if reuse=='provider_id': second['record_sha256']='b'*64
    if reuse=='export_hash': second['provider_request_id']='different'
    with pytest.raises(ValueError,match='provider_evidence_already_used'):
        x.reconcile('two',usage,240,second)
    assert x.request('two')['status']=='UNKNOWN'
    assert x.db.execute('SELECT count(*) FROM reconciliations').fetchone()[0]==1
    assert x.usage()==(2,180,30,600)
    with pytest.raises(ValueError,match='stage_billing_unknown'):
        x.reserve('three','run','r','ada','third',amount)
    x.reconcile('two',usage,240,dict(evidence,provider_request_id='distinct',record_sha256='c'*64))
    assert x.usage()==(2,160,20,480)
    x.close()



def crash_after_guarded_reservation(directory):
    import os
    x=StageLedger(directory,PLAN)
    with x.sender_guard():
        x.reserve('crashed','run','r','ada','projection',Reservation(100,20,360))
        os._exit(7)  # No finally, UNKNOWN handler, or explicit lock release.


def test_actual_process_death_allows_audited_pending_reconciliation(tmp_path):
    x=ledger(tmp_path);x.close()
    p=multiprocessing.get_context('spawn').Process(target=crash_after_guarded_reservation,args=(tmp_path,))
    p.start()
    try:
        p.join(60);assert p.exitcode==7
    finally:
        if p.is_alive():p.terminate();p.join(5)
    x=StageLedger(tmp_path,PLAN)
    assert x.request('crashed')['status']=='PENDING'
    x.reconcile('crashed',{'input_tokens':80,'output_tokens':10},240,billing_evidence())
    assert x.request('crashed')['status']=='RECONCILED'
    assert x.db.execute('SELECT previous_status,proof FROM recovery_events').fetchone()==('PENDING','exclusive_sender_guard_acquired')
    assert x.db.execute('SELECT previous_error FROM reconciliations').fetchone()[0]=='orphaned_pending_no_active_sender'
    x.reserve('next','run','r','ada','next',Reservation(100,20,360))
    assert x.usage()==(2,180,30,600)
    x.close()


def test_active_sender_cannot_be_reconciled(tmp_path):
    x=ledger(tmp_path);y=StageLedger(tmp_path,PLAN)
    with x.sender_guard():
        x.reserve('active','run','r','ada','projection',Reservation(100,20,360))
        with pytest.raises(ValueError,match='stage_sender_active'):
            y.reconcile('active',{'input_tokens':80,'output_tokens':10},240,billing_evidence())
        assert x.request('active')['status']=='PENDING'
    x.unknown('active','timeout_unknown')
    y.reconcile('active',{'input_tokens':80,'output_tokens':10},240,billing_evidence())
    x.close();y.close()


def test_owner_amendment_retains_unknown_and_all_counters(tmp_path):
    from ada.cli_gate_a import PLAN_V5 as revised
    x=ledger(tmp_path); amount=Reservation(24576,8202,114768)
    x.reserve('old','run','R','ada','old',amount); x.unknown('old','timeout_unknown')
    before=x.request('old'); usage=x.usage()
    stale=StageLedger(tmp_path,PLAN)
    x.amend_plan(revised,{'url':'https://github.com/example/approved','body_sha256':'a'*64})
    assert x.request('old')==before and x.usage()==usage
    with pytest.raises(ValueError,match='stage_plan_changed'):
        stale.reserve('stale','run','R','ada','h',amount)
    stale.close();x.close()
    y=StageLedger(tmp_path,revised)
    y.register_run('new',{'commit':'two'})
    y.reserve('next','new','R','ada','new',amount)
    assert y.usage()==(2,49152,16404,229536)
    assert y.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==1
    # Unknown original request never becomes a replay or a fake settled response.
    with pytest.raises(ValueError,match='request_billing_unknown'):
        y.reserve('old','run','R','ada','old',amount)
    # PENDING, including crashed senders, is not treated as a bounded timeout.
    with pytest.raises(ValueError,match='stage_billing_unknown'):
        y.reserve('concurrent','new','R','ada','h',amount)
    y.unknown('next','timeout_unknown')
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        y.reserve('over','new','R','ada','h',Reservation(1,1,10000000-229536+1))
    y.close()


def test_amendment_cannot_raise_budget_change_model_or_touch_active_request(tmp_path):
    from copy import deepcopy
    from ada.cli_gate_a import PLAN_V22 as revised
    x=ledger(tmp_path); evidence={'url':'https://example.org/approval','body_sha256':'a'*64}
    for field,value in [('model','other-model'),('max_completion_tokens',999999)]:
        changed=dict(revised,**{field:value})
        with pytest.raises(ValueError,match='invalid_plan_amendment'): x.amend_plan(changed,evidence)
    changed=deepcopy(revised);changed['limits']['stage']['cost_micros']=10000001
    with pytest.raises(ValueError,match='invalid_plan_amendment'): x.amend_plan(changed,evidence)
    x.reserve('pending','run','R','ada','h',Reservation(1,1,10))
    with pytest.raises(ValueError,match='stage_pending_request'): x.amend_plan(revised,evidence)
    x.close()


def test_usage_overrun_still_blocks_under_continuation_policy(tmp_path):
    from ada.cli_gate_a import PLAN_V22 as revised
    x=StageLedger(tmp_path,revised);x.register_run('run',{})
    x.reserve('overrun','run','R','ada','h',Reservation(10,10,100))
    assert not x.settle('overrun',{'input_tokens':11,'output_tokens':10},102,'{}')
    assert x.usage()[3]==102
    with pytest.raises(ValueError,match='stage_billing_unknown'):
        x.reserve('next','run','R','ada','h',Reservation(10,10,100))
    x.close()


def test_long_timeout_only_for_readiness_configuration():
    from dataclasses import replace
    assert replace(config(),timeout_seconds=180).timeout_seconds==180
    with pytest.raises(ValueError,match='invalid_cloud_config'): replace(config(),timeout_seconds=181)
    with pytest.raises(ValueError,match='invalid_cloud_config'):
        replace(config(),timeout_seconds=180,data_rule='synthetic_only')


def test_not_evaluated_still_requires_complete_requirement_definition():
    from ada.domain.readiness import DataRequirement
    from tests.integration.test_gate_a_route import requirements
    r=requirements()[1]
    for field in ('entities','information','source_conditions','acceptance'):
        with pytest.raises(ValueError,match='requirement_definition_incomplete'):
            DataRequirement.parse(dict(r,**{field:[]}),r['specification_refs'])


def test_projection_compacts_samples_without_mutating_evidence(monkeypatch):
    from dataclasses import replace
    from ada.adapters.readiness_model import ReadinessModel
    envelope={'role':'ada','specification':{},'state':{},'observations':[
        {'id':'ev1','tool':'inspect_source','observation':{'rows':[{'value':'x'*2000} for _ in range(6)],'matching_rows':100}}
    ],'documents':{}}
    original=json.dumps(envelope)
    model=ReadinessModel(replace(config(),max_input_bytes=11000),None)
    payload=model.project(envelope)
    context=json.loads(payload['messages'][1]['content'])['context']
    obs=context['observations'][0]['observation']
    assert obs['matching_rows']==100 and len(obs['rows'])==1
    assert obs['projection_omitted_rows']==5 and obs['sample_truncated']
    assert json.dumps(envelope)==original


def test_legacy_billing_reconciliation_does_not_require_continuation_comment(monkeypatch):
    import hashlib
    from types import SimpleNamespace
    import ada.cli_gate_a as cli
    body='本阶段合计人民币 ¥10 的模型 API 预算 '+cli.MODEL
    item={'number':30,'user':{'login':'yuhong-zhang202'},'state':'open',
          'html_url':'https://github.com/yuhong-zhang202/ADA/issues/30','body':body}
    monkeypatch.setattr(cli.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0,stdout=json.dumps(item)))
    def absent(*args): raise ValueError('continuation_authorization_unavailable')
    monkeypatch.setattr(cli,'continuation_authorization',absent)
    old={'issue_url':item['html_url'],'author':item['user']['login'],
         'body_sha256':hashlib.sha256(body.encode()).hexdigest()}
    assert cli.authenticated_authorization(old)==old
    with pytest.raises(ValueError,match='continuation_authorization_unavailable'):
        cli.authenticated_authorization()
    with pytest.raises(ValueError,match='issue_authorization_changed'):
        cli.authenticated_authorization(dict(old,body_sha256='changed'))


def test_native_schema_binds_public_contracts_and_known_refs():
    from ada.adapters.readiness_schema import action_format
    from ada.domain.readiness import TOOLS
    envelope={'role':'ada','state':{'phase':'investigation','known_evidence':[{'id':'E1'},{'id':'E2'}]}}
    schema=action_format(envelope)['json_schema']['schema']
    assert set(schema['required'])=={'tool','parameters','reason','evidence_ids'}
    assert schema['properties']['evidence_ids']['items']['enum']==['E1','E2']
    for rule in schema['allOf']:
        name=rule['if']['properties']['tool']['const']
        params=rule['then']['properties']['parameters']
        assert set(params['required'])==set(TOOLS[name]) and params['additionalProperties'] is False
    envelope['state']['phase']='requirements';envelope['state']['known_evidence']=[]
    schema=action_format(envelope)['json_schema']['schema']
    assert schema['properties']['tool']['enum']==['draft_requirements']
    assert schema['properties']['evidence_ids']['maxItems']==0


def test_native_schema_does_not_replace_host_response_validation():
    from ada.adapters.readiness_model import ReadinessModel
    class BrokenProvider:
        def post(self,c,p):
            return {'model':c.model_id,'choices':[{'finish_reason':'stop','message':{'content':'{"tool":"discover_sources","parameters":{}}'}}],
                    'usage':{'prompt_tokens':10,'completion_tokens':20}}
    raw,usage=ReadinessModel(config(),BrokenProvider()).propose_projected({})
    assert usage['error']=='invalid_proposal' and usage['input_tokens']==10


def test_nested_requirement_contract_and_precise_scope_feedback():
    from copy import deepcopy
    from ada.domain.readiness import DataRequirement,validate_revision
    from ada.adapters.readiness_schema import requirement_schema
    from tests.integration.test_gate_a_route import requirements
    old=requirements();schema=requirement_schema({'state':{'requirements':old}})
    assert set(schema['required'])==set(old[0]) and not schema['additionalProperties']
    assert 'version' not in schema['properties']
    assert schema['properties']['acceptance']['minItems']==1
    # Per-id invariants remain authoritative host checks, not duplicated schema.
    assert 'allOf' not in schema
    changed=deepcopy(old);changed[0]['specification_refs'].append('S8')
    with pytest.raises(ValueError,match='requirement_revision_scope_changed:R1:specification_refs'):
        validate_revision(old,changed)
    with pytest.raises(ValueError,match='requirement_contract:unexpected_fields'):
        DataRequirement.parse(dict(old[0],version='host-generated'),['S1','S2'])
    malformed=deepcopy(old[0]);malformed['acceptance [']=malformed.pop('acceptance')
    with pytest.raises(ValueError,match='requirement_contract:missing_acceptance'):
        DataRequirement.parse(malformed,['S1','S2'])


def test_initial_deep_scope_is_authorization_not_model_choice():
    from ada.domain.readiness import validate_scope
    from ada.cli_gate_a import APPROVED_VALIDATION_SCOPE
    from tests.integration.test_gate_a_route import requirements
    rs=requirements();validate_scope(rs,APPROVED_VALIDATION_SCOPE)
    rs[1]['coverage']='deep'
    with pytest.raises(ValueError,match='deep_scope_outside_authorization:R2'):
        validate_scope(rs,APPROVED_VALIDATION_SCOPE)
    rs=requirements();rs[0]['specification_refs']=['S1'];rs[1]['specification_refs'].append('S2')
    with pytest.raises(ValueError,match='authorized_deep_scope_incomplete'):
        validate_scope(rs,APPROVED_VALIDATION_SCOPE)


def test_sparse_revision_preserves_omitted_definitions_and_requires_deep_review():
    from copy import deepcopy
    from ada.domain.readiness import merge_revision
    from tests.integration.test_gate_a_route import requirements
    old=requirements();before=deepcopy(old)
    update=dict(old[0],information=['new observed operand'])
    merged=merge_revision(old,[update])
    assert merged[0]==update and merged[1]==old[1] and old==before
    with pytest.raises(ValueError,match='requirement_deep_revision_incomplete'):
        merge_revision(old,[old[1]])
    with pytest.raises(ValueError,match='requirement_duplicate_updates'):
        merge_revision(old,[update,update])
    with pytest.raises(ValueError,match='requirement_revision_scope_changed'):
        merge_revision(old,[dict(update,coverage='not_evaluated')])


def test_v5_only_uses_original_call_and_currency_limits(tmp_path):
    from ada.cli_gate_a import PLAN_V5 as last,PLAN_V4
    x=StageLedger(tmp_path,PLAN_V4);x.register_run('old',{})
    ev={'url':'https://github.com/example/issue#decision','body_sha256':'a'*64}
    x.amend_plan(last,ev)
    assert x.plan['limits']==PLAN_V4['limits'] and x.plan['max_runs']==9
    assert x.db.execute('SELECT count(*) FROM runs').fetchone()[0]==1
    with pytest.raises(ValueError,match='invalid_plan_amendment'):
        x.amend_plan(dict(last,max_runs=13),ev)
    with pytest.raises(ValueError,match='invalid_plan_amendment'):
        x.amend_plan(dict(last,version='new-version',max_runs=27),ev)
    x.close()


@pytest.mark.parametrize('attack',['demote','rebind','unrelated_new_deep'])
def test_requirement_refinement_preserves_deep_scope(attack):
    from copy import deepcopy
    from ada.domain.readiness import validate_revision
    from tests.integration.test_gate_a_route import requirements
    previous=requirements();revised=deepcopy(previous)
    if attack=='demote': revised[0]['coverage']='not_evaluated';revised[1]['coverage']='deep'
    elif attack=='rebind': revised[0]['specification_refs']=['S8']
    else: revised.append(dict(revised[1],id='new_deep',coverage='deep'))
    with pytest.raises(ValueError,match='requirement_revision_scope_changed'):
        validate_revision(previous,revised)


def test_one_format_repair_persists_across_restart_and_counts_budget(tmp_path,monkeypatch):
    from ada.cli_gate_a import PLAN_V22 as current
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Transport:
        calls=0
        def post(self,c,p):
            self.calls+=1
            action={'tool':'discover_sources','parameters':{}}
            if self.calls==2: action.update(reason='discover permitted sources',evidence_ids=[])
            return {'model':c.model_id,'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}],
                    'usage':{'prompt_tokens':100,'completion_tokens':50}}
    t=Transport();x=StageLedger(tmp_path,current);x.register_run('run',{})
    m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    envelope={'role':'ada','specification':{},'state':{},'observations':[],'documents':{}}
    raw,usage=m.propose(envelope,'first','R');assert usage['format_repair']['failed_request_id']=='first'
    assert x.usage()[0]==2 and x.usage()[3]==1200 and t.calls==2
    x.close();x=StageLedger(tmp_path,current)
    m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    assert m.propose(envelope,'first','R')[0]==raw and t.calls==2
    with pytest.raises(ModelCallError,match='format_repair_limit'):m.propose(envelope,'second','R')
    assert t.calls==3 and x.usage()[0]==3
    assert x.request('first')['error']=='invalid_proposal'
    x.close()


def test_format_repair_cannot_change_action(tmp_path,monkeypatch):
    from ada.cli_gate_a import PLAN_V22 as current
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Transport:
        calls=0
        def post(self,c,p):
            self.calls+=1
            action={'tool':'discover_sources','parameters':{}}
            if self.calls==2: action={'tool':'finish','parameters':{'reason':'false finish'},'reason':'different action','evidence_ids':[]}
            return {'model':c.model_id,'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}],
                    'usage':{'prompt_tokens':100,'completion_tokens':50}}
    x=StageLedger(tmp_path,current);x.register_run('run',{});t=Transport()
    m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    with pytest.raises(ModelCallError,match='format_repair_changed_action'):
        m.propose({'role':'ada','specification':{},'state':{},'observations':[],'documents':{}},'first','R')
    assert t.calls==2 and x.usage()[0]==2
    x.close()


@pytest.mark.parametrize('raw',['{"tool":"refine_requirements","parameters":',
    '{"parameters":{}}','{"tool":"refine_requirements"}','[]'])
def test_format_repair_rejects_unverifiable_original_without_second_call(tmp_path,monkeypatch,raw):
    from ada.cli_gate_a import PLAN_V22 as current
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Transport:
        calls=0
        def post(self,c,p):
            self.calls+=1
            return {'model':c.model_id,'choices':[{'finish_reason':'stop','message':{'content':raw}}],
                    'usage':{'prompt_tokens':100,'completion_tokens':50}}
    x=StageLedger(tmp_path,current);x.register_run('run',{});t=Transport()
    m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    envelope={'role':'ada','specification':{},'state':{},'observations':[],'documents':{}}
    for _ in range(2):
        with pytest.raises(ModelCallError,match='format_repair_unverifiable_action'):
            m.propose(envelope,'first','R')
    assert t.calls==1 and x.usage()[0]==1
    assert x.request('first')['status']=='SETTLED' and x.request('first')['response']==raw
    x.close()


@pytest.mark.parametrize("revision,historical,old_runs,additional",[("v6",60,9,24),("v7",79,10,24),("v8",94,11,24),("v9",113,12,24),("v10",132,13,24),("v11",155,14,24),("v12",178,15,24),("v13",194,16,22),("v14",197,17,22),("v15",204,18,20),("v16",209,19,20),("v17",213,20,20)])
def test_continuation_uses_remaining_cost_and_preserves_entire_history(tmp_path,revision,historical,old_runs,additional):
    from copy import deepcopy
    from ada.cli_gate_a import PLAN,PLAN_V5,PLAN_V6,PLAN_V7,PLAN_V8,PLAN_V9,PLAN_V10,PLAN_V11,PLAN_V12,PLAN_V13,PLAN_V14,PLAN_V15,PLAN_V16,PLAN_V17
    previous,revised={"v6":(PLAN_V5,PLAN_V6),"v7":(PLAN_V6,PLAN_V7),"v8":(PLAN_V7,PLAN_V8),"v9":(PLAN_V8,PLAN_V9),"v10":(PLAN_V9,PLAN_V10),"v11":(PLAN_V10,PLAN_V11),"v12":(PLAN_V11,PLAN_V12),"v13":(PLAN_V12,PLAN_V13),"v14":(PLAN_V13,PLAN_V14),"v15":(PLAN_V14,PLAN_V15),"v16":(PLAN_V15,PLAN_V16),"v17":(PLAN_V16,PLAN_V17)}[revision]
    x=StageLedger(tmp_path,previous)
    from ada.cli_gate_a import existing_plan
    assert existing_plan(tmp_path)==previous  # CLI must recognize the actual prior ledger before migration.
    ev={'url':'https://github.com/example/issue#v6','body_sha256':'b'*64}
    # The same 84-call plan is unsafe without already settled history.
    with pytest.raises(ValueError,match='amendment_remaining_budget_insufficient'):
        x.amend_plan(revised,ev)
    for n in range(historical):
        run_id=f'old{n*old_runs//historical}'
        x.register_run(run_id,{})
        amount=Reservation(24576,8202,114768) if n==0 else Reservation(1,1,10)
        x.reserve(f'old{n}',run_id,'R','ada',str(n),amount)
        if n==0: x.unknown(f'old{n}','timeout_unknown')
        else: assert x.settle(f'old{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    before=x.usage();rows=x.db.execute('SELECT * FROM requests ORDER BY id').fetchall()
    x.amend_plan(revised,ev)
    assert x.usage()==before and x.db.execute('SELECT * FROM requests ORDER BY id').fetchall()==rows
    assert x.plan['limits']['stage']['calls']-before[0]==additional
    assert before[3]+additional*revised['max_reservation_per_call_micros']<10000000
    x.register_run('last',{})
    with pytest.raises(ValueError,match='stage_run_limit'): x.register_run('extra',{})
    for n in range(additional):
        x.reserve(f'new{n}','last','R','planning_owner' if n==additional-1 else 'ada',str(n),Reservation(1,1,10))
        assert x.settle(f'new{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        x.reserve('overflow','last','R','ada','end',Reservation(1,1,10))
    changed=deepcopy(revised);changed['limits']['stage']['calls']=revised['limits']['stage']['calls']+1
    with pytest.raises(ValueError,match='invalid_plan_amendment'): x.amend_plan(changed,ev)
    x.close()


@pytest.mark.parametrize('replacement',[True,1.0])
def test_format_repair_cannot_change_json_parameter_types(tmp_path,monkeypatch,replacement):
    from ada.cli_gate_a import PLAN_V22 as current
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    class Transport:
        calls=0
        def post(self,c,p):
            self.calls+=1
            action={'tool':'inspect_source','parameters':{'source':'orders','where':{'flag':1}}}
            if self.calls==2:
                action['parameters']['where']['flag']=replacement
                action.update(reason='shape only',evidence_ids=['E1'])
            return {'model':c.model_id,'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}],
                    'usage':{'prompt_tokens':100,'completion_tokens':50}}
    x=StageLedger(tmp_path,current);x.register_run('run',{});t=Transport()
    m=StageAccountedModel(ReadinessModel(config(),t),x,'run',lambda:None)
    with pytest.raises(ModelCallError,match='format_repair_changed_action'):
        m.propose({'role':'ada','specification':{},'state':{'known_evidence':[{'id':'E1'}]},'observations':[],'documents':{}},'first','R')
    assert t.calls==2 and x.usage()[0]==2
    x.close()


def test_owner_receives_explicit_nested_contract_and_exact_public_identity(source):
    from ada.adapters.readiness_model import ReadinessModel
    envelope={'role':'planning_owner','specification':{},'observations':[],
        'state':{'requested_scope':'approve_sandbox_identity_view'},'documents':source.rules}
    payload=ReadinessModel(config(),None).project(envelope)
    schema=payload['response_format']['json_schema']['schema']
    assert 'allOf' not in schema
    assert set(schema['properties'])=={'reason','evidence_ids','tool','parameters'}
    params=schema['properties']['parameters']
    assert set(params['required'])=={'actor','scope','document_ids','decision','explanation'}
    assert params['properties']['actor']=={'const':source.rules['actor']['id']}
    assert source.rules['actor']['id']!=source.rules['actor']['role']
    assert params['properties']['scope']=={'const':envelope['state']['requested_scope']}
    assert params['properties']['decision']['enum']==['approve','unknown','deny']
    assert params['properties']['document_ids']['items']['enum']==[d['id'] for d in source.rules['facts']]
    content=json.loads(payload['messages'][1]['content'])
    assert content['response_schema']==schema
    assert content['context']['observations']==[] and content['context']['specification']=={}
    assert schema['properties']['evidence_ids']['maxItems']==0


@pytest.mark.parametrize('failure,attempts', [('HTTP 503',2),('HTTP 403',1),('unknown denial',1)])
def test_authorization_read_retry_is_bounded_and_never_retries_denial(monkeypatch,failure,attempts):
    from types import SimpleNamespace
    from ada import cli_gate_a as cli
    calls=[]
    def fake(*args,**kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=1,stdout='',stderr=failure)
    monkeypatch.setattr(cli.subprocess,'run',fake)
    with pytest.raises(ValueError,match='github_authorization_unavailable'):
        cli.authorization_json('repos/example/issue','github_authorization_unavailable')
    assert len(calls)==attempts


def test_transient_authorization_read_can_recover_without_relaxing_validation(monkeypatch):
    from types import SimpleNamespace
    from ada import cli_gate_a as cli
    calls=[]
    def fake(*args,**kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=1,stdout='',stderr='HTTP 502') if len(calls)==1 else SimpleNamespace(returncode=0,stdout='{"id":123}',stderr='')
    monkeypatch.setattr(cli.subprocess,'run',fake)
    assert cli.authorization_json('repos/example/issue','unavailable')=={'id':123}
    assert len(calls)==2


def test_authorization_failure_keeps_category_before_any_reservation(tmp_path):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    x=ledger(tmp_path)
    def unavailable(): raise ValueError('continuation_authorization_unavailable')
    m=StageAccountedModel(ReadinessModel(config(),None),x,'run',unavailable)
    with pytest.raises(ModelCallError,match='continuation_authorization_unavailable'):
        m.propose({'role':'ada','specification':{},'state':{},'observations':[],'documents':{}},'first','R')
    assert x.usage()[0]==0
    x.close()


@pytest.mark.parametrize('proof',['absent','uncited','stale','current'])
def test_summarized_revision_needs_cited_full_current_definition(proof):
    from ada.domain.readiness import DataRequirement,validate_revision_access
    from tests.integration.test_gate_a_route import requirements
    original=[DataRequirement.parse(r,[f'S{i}' for i in range(1,9)]).record() for r in requirements()]
    updated=dict(original[1]);updated.pop('version');updated['information']=['explicit revised condition']
    updated=DataRequirement.parse(updated,[f'S{i}' for i in range(1,9)]).record()
    definition=dict(original[1]);definition['version']='stale' if proof=='stale' else definition['version']
    evidence=[] if proof=='absent' else [{'id':'read-id','tool':'read_requirement','observation':{'requirement':definition}}]
    cited=[] if proof=='uncited' else ['read-id']
    if proof=='current':validate_revision_access(original,[updated],evidence,cited)
    else:
        with pytest.raises(ValueError,match='requirement_revision_needs_full_definition:R2'):
            validate_revision_access(original,[updated],evidence,cited)
    # An identical resubmission cannot erase information and needs no extra read.
    validate_revision_access(original,[original[1]],[],[])


def test_model_failure_category_is_diagnostic_without_raw_exception_leak():
    from ada.agent.readiness import model_failure_category
    from ada.adapters.cloud import ModelCallError
    assert model_failure_category(ValueError('stage_budget_exhausted'))=='stage_budget_exhausted'
    assert model_failure_category(ModelCallError('continuation_authorization_unavailable'))=='continuation_authorization_unavailable'
    assert model_failure_category(ValueError('arbitrary-sensitive-exception-text'))=='ValueError'


def test_authorization_timeout_is_bounded_and_bad_json_is_not_retried(monkeypatch):
    from types import SimpleNamespace
    from ada import cli_gate_a as cli
    calls=[]
    def timeout(*args,**kwargs):
        calls.append(args)
        raise cli.subprocess.TimeoutExpired('gh',20)
    monkeypatch.setattr(cli.subprocess,'run',timeout)
    with pytest.raises(ValueError,match='unavailable'): cli.authorization_json('repo','unavailable')
    assert len(calls)==2
    calls.clear()
    def bad(*args,**kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0,stdout='[]',stderr='')
    monkeypatch.setattr(cli.subprocess,'run',bad)
    with pytest.raises(ValueError,match='unavailable'): cli.authorization_json('repo','unavailable')
    assert len(calls)==1


def test_projection_deduplicates_only_identical_parameter_metadata():
    from ada.adapters.readiness_model import ReadinessModel
    envelope={'role':'ada','specification':{},'documents':{},'state':{'known_evidence':[
        {'id':'E1','tool':'inspect_source','parameters':{'where':{'flag':1}}},
        {'id':'E2','tool':'inspect_source','parameters':{'where':{'flag':True}}}]},'observations':[
        {'id':'E1','tool':'inspect_source','parameters':{'where':{'flag':1}},'observation':{'matching_rows':2}},
        {'id':'E2','tool':'inspect_source','parameters':{'where':{'flag':1}},'observation':{'matching_rows':3}}]}
    before=canonical(envelope)
    payload=ReadinessModel(config(),None).project(envelope)
    projected=json.loads(payload['messages'][1]['content'])['context']
    assert canonical(envelope)==before
    assert 'parameters' not in projected['observations'][0]
    assert projected['state']['known_evidence'][0]['parameters']==envelope['observations'][0]['parameters']
    assert projected['observations'][1]['parameters']==envelope['observations'][1]['parameters']
    assert projected['observations'][0]['observation']=={'matching_rows':2}


@pytest.mark.parametrize('following_observations',[0,2])
def test_explicit_retrieval_over_budget_stops_without_truncating(following_observations):
    from ada.adapters.readiness_model import ReadinessModel
    from ada.adapters.cloud import ModelCallError
    envelope={'role':'ada','specification':{},'documents':{},'state':{},'observations':[
        {'id':'E1','tool':'retrieve_evidence','observation':{'rows':[{'value':'x'*6000} for _ in range(6)]}}]}
    envelope['observations'] += [{'id':f'E{i+2}','tool':'profile_source','observation':{'rows':1}}
                                for i in range(following_observations)]
    before=canonical(envelope)
    with pytest.raises(ModelCallError,match='input_projection_too_large'):
        ReadinessModel(config(),None).project(envelope)
    assert canonical(envelope)==before
