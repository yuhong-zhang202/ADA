"""Explicit scripted-model regression; not evidence of autonomous LLM performance."""
import json
from pathlib import Path
import pytest
from ada.adapters.catalog import CatalogSource
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from ada.tools.readiness import ReadinessTools
from testbed.manufacturing.prepare import prepare
from tests.unit.test_gate_a import view


def requirements():
    common={'entities':['business entities'],'information':['required business facts'],'relationships':['cross-source identity'],
        'freshness':'confirm documented freshness','source_conditions':['authorized sources'],
        'dependencies':[],'acceptance':['independent actual-data checks'],'criticality':'critical','alternative':'seek authorized alternative evidence'}
    return [dict(common,id='R1',capability='发货判断',description='Shipping data conditions',specification_refs=['S1','S2'],coverage='deep'),
            dict(common,id='R2',capability='其余完整能力',description='Coordination, approval, changes and historical risk',specification_refs=['S3','S4','S5','S6','S7','S8'],coverage='not_evaluated')]


class Scripted:
    def __init__(self,source,order=None):
        self.source=source;self.calls=0
        self.order=order or ['orders','inventory','production','quality','dispatch','identities']

    def propose(self,envelope,request_id,requirement_id):
        state=envelope['state'];n=int(request_id.split(':')[-1]);self.calls+=1
        if n==0: tool,p='draft_requirements',{'requirements':requirements()}
        elif n==1: tool,p='discover_sources',{}
        elif n<8: tool,p='inspect_source',{'source':self.order[n-2],'where':{}}
        elif n==8: tool,p='refine_requirements',{'requirements':requirements()}
        elif n==9:
            tool,p='align_plan',{'questions':['Confirm sandbox scope'], 'bindings':{'R1':[c['id'] for c in state['discovery']['acceptance_catalog']['checks']]}, 'mapping_source':'identities','data_sources':['orders','inventory','production','quality','dispatch'],'unresolved':[]}
        elif n==10:tool,p='prepare_view',{'plan_id':state['plan_id']}
        elif n==11:tool,p='accept_requirements',{}
        else:tool,p='finish',{'reason':'Independent acceptance completed'}
        refs=[x['id'] for x in state['known_evidence']][-1:]
        return json.dumps({'tool':tool,'parameters':p,'reason':'Resolve current data uncertainty using the declared tool','evidence_ids':refs}),{'offline':True}


class OfflineRunner:
    """Only a unit/integration test double. Real Docker tested separately."""
    def __init__(self,source,directory):self.source,self.directory,self.calls=source,directory,0
    def run_tabular(self,*args):
        from types import SimpleNamespace
        self.calls+=1;self.directory.mkdir()
        view(self.source,self.directory/'view.tsv')
        (self.directory/'mapping.tsv').write_text('test-double')
        (self.directory/'boundary.txt').write_text('OFFLINE_TEST_DOUBLE')
        return SimpleNamespace(exit_code=0,timed_out=False,attempt_id='offline-attempt',output_dir=self.directory)


def setup(tmp_path):
    prepare(tmp_path/'environment');source=CatalogSource(tmp_path/'environment')
    runner=OfflineRunner(source,tmp_path/'artifact');tools=ReadinessTools(source,runner)
    store=ReadinessStore(tmp_path/'runs');model=Scripted(source)
    return source,runner,tools,store,model


def test_cli_harness_route_offline_and_resume(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'source':source.version,'code':'test'}
    result=run(source,model,tools,store,manifest,offline_owner=True,pause_after=10)
    assert result['stop_reason']=='PAUSED_CHECKPOINT' and runner.calls==0
    run_id=store.run_id;store.close()
    store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,manifest,offline_owner=True)
    assert result['after']['passed'] and result['requirements'][0]['data_check_outcome']=='FIXED'
    assert result['requirements'][0]['outcome']=='INCOMPLETE'
    assert result['requirements'][1]['coverage']=='not_evaluated' and result['requirements'][1]['outcome'] is None
    calls=model.calls
    replay=run(source,model,tools,store,manifest,offline_owner=True)
    assert replay==result and model.calls==calls and runner.calls==1
    events=store.events()
    assert any(e['kind']=='gate' for e in events) and any(e['kind']=='before_acceptance' for e in events)


def test_alternative_investigation_order(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    model.order=list(reversed(model.order))
    assert run(source,model,tools,store,{},offline_owner=True)['after']['passed']


def test_unchecked_free_text_condition_cannot_be_signed_fixed(tmp_path):
    source,runner,tools,store,scripted=setup(tmp_path)
    class ExtraCondition:
        def propose(self,envelope,*args):
            raw,usage=scripted.propose(envelope,*args)
            action=json.loads(raw)
            if action['tool'] in {'draft_requirements','refine_requirements'}:
                action['parameters']['requirements'][0]['acceptance'].append(
                    'Every customer has confirmed the latest proposed shipping date.')
            return json.dumps(action),usage
    result=run(source,ExtraCondition(),tools,store,{},offline_owner=True)
    assert result['after']['passed']  # Real deterministic checks do not test this claim.
    assert result['requirements'][0]['outcome']=='INCOMPLETE'
    assert result['requirements'][0]['data_check_outcome']=='FIXED'
    assert result['requirements'][0]['semantic_coverage']=='UNVERIFIED'
    assert result['stop_reason']=='DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING'


@pytest.mark.parametrize('resume_after_preparation',[False,True])
def test_harness_validates_artifact_before_model_can_finish(tmp_path,resume_after_preparation):
    source,runner,tools,store,scripted=setup(tmp_path)
    class EarlyFinish(Scripted):
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1])
            if n==11:
                return json.dumps({'tool':'finish','parameters':{'reason':'Model claims sufficient data'},
                    'reason':'Model claims sufficient data','evidence_ids':[]}),{'offline':True}
            return super().propose(envelope,request_id,requirement_id)
    model=EarlyFinish(source)
    if resume_after_preparation:
        paused=run(source,model,tools,store,{},offline_owner=True,pause_after=11)
        assert paused['stop_reason']=='PAUSED_CHECKPOINT' and runner.calls==1
        run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,{},offline_owner=True)
    assert result['after'] and result['after']['passed']
    assert runner.calls==1 and result['model_proposals']==12
    assert result['requirements'][0]['data_check_outcome']=='FIXED'
    assert result['requirements'][0]['outcome']=='INCOMPLETE'
    actions=[e['payload'] for e in store.events() if e['kind']=='action']
    assert len([a for a in actions if a.get('origin')=='harness' and a['tool']=='accept_requirements'])==1
    store.close()


@pytest.mark.parametrize('validator_fails',[False,True])
def test_mandatory_validation_uses_no_model_and_does_not_retry_errors(tmp_path,validator_fails):
    source,runner,tools,store,scripted=setup(tmp_path)
    run(source,scripted,tools,store,{},offline_owner=True,pause_after=11)
    state=store.load();state['model_calls']=22;store.save(state)
    calls=[];original=tools.accept
    def checked(path=None):
        calls.append(path)
        if validator_fails: raise OSError('test diagnostic must not be logged')
        return original(path)
    tools.accept=checked
    class NoModel:
        def propose(self,*args): raise AssertionError('No model calls after exhaustion')
    result=run(source,NoModel(),tools,store,{},offline_owner=True)
    assert len(calls)==1 and runner.calls==1
    if validator_fails:
        assert result['after'] is None and result['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM'
        assert store.load()['last_error']['reason']=='OSError'
    else:
        assert result['after']['passed'] and result['stop_reason']=='INCOMPLETE_CALL_LIMIT'
    store.close()


@pytest.mark.parametrize('pause',[False,True])
def test_source_acceptance_cannot_suppress_new_artifact_validation(tmp_path,pause):
    source,runner,tools,store,scripted=setup(tmp_path)
    class SourceFirst(Scripted):
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1])
            refs=[e['id'] for e in envelope['state']['known_evidence']][-1:]
            if n in (10,12):
                tool,p=('accept_requirements',{}) if n==10 else ('finish',{'reason':'Prepared view exists'})
                return json.dumps({'tool':tool,'parameters':p,'reason':'Check current inputs','evidence_ids':refs}),{'offline':True}
            return super().propose(envelope,request_id if n!=11 else request_id.rsplit(':',1)[0]+':10',requirement_id)
    model=SourceFirst(source)
    if pause:
        paused=run(source,model,tools,store,{},offline_owner=True,pause_after=12)
        assert paused['artifact'] and paused['after'] is None
        run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,{},offline_owner=True)
    assert result['after']['passed'] and result['after']['artifact_sha256']
    assert runner.calls==1
    acceptances=[e['payload'] for e in store.events() if e['kind']=='acceptance']
    assert len(acceptances)==2 and acceptances[0]['artifact_sha256'] is None
    assert not acceptances[0]['passed'] and acceptances[1]['passed']
    assert any(e['kind']=='acceptance_invalidated' for e in store.events())
    store.close()


def test_pending_effect_never_repeats(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    run(source,model,tools,store,{},offline_owner=True,pause_after=10)
    state=store.load();state['pending_effect']=True;store.save(state)
    result=run(source,model,tools,store,{},offline_owner=True)
    assert result['stop_reason']=='SYSTEM_BLOCKED_UNKNOWN_EFFECT' and runner.calls==0


def test_changed_approval_rejected_before_effect(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    run(source,model,tools,store,{},offline_owner=True,pause_after=10)
    state=store.load();state['approval']['plan_id']='different';store.save(state)
    result=run(source,model,tools,store,{},offline_owner=True)
    assert not result['after'] and runner.calls==0


def test_all_contexts_fit_versioned_adapter_and_exclude_gt(tmp_path):
    from ada.adapters.readiness_model import ReadinessModel
    from tests.unit.test_gate_a import config
    from ada.cli_gate_a import PLAN as current_plan
    from dataclasses import replace
    cfg=replace(config(),max_input_bytes=current_plan['max_input_bytes'],max_input_tokens=current_plan['max_input_tokens'])
    source,runner,tools,store,scripted=setup(tmp_path)
    class Checking:
        def propose(self,envelope,*args):
            payload=ReadinessModel(cfg,None).project(envelope)
            from ada.adapters.catalog import canonical
            assert len(canonical(payload))+512<=cfg.max_input_tokens
            encoded=json.dumps(payload)
            assert 'canonical_mapping' not in encoded and 'raw_reference' not in encoded
            return scripted.propose(envelope,*args)
    result=run(source,Checking(),tools,store,{},offline_owner=True)
    assert result['after'] and result['after']['passed'],result['stop_reason']


@pytest.mark.parametrize('mutation',['delete','change','malformed'])
def test_completed_replay_rechecks_actual_artifact(tmp_path,mutation):
    source,runner,tools,store,model=setup(tmp_path)
    result=run(source,model,tools,store,{},offline_owner=True)
    assert result['requirements'][0]['data_check_outcome']=='FIXED'
    assert result['requirements'][0]['outcome']=='INCOMPLETE'
    path=Path(result['artifact']['view_path'])
    if mutation=='delete': path.unlink()
    elif mutation=='change': path.write_text(path.read_text().splitlines()[0]+'\n')
    else: path.write_text('invalid')
    calls=model.calls
    result=run(source,model,tools,store,{},offline_owner=True)
    assert result['stop_reason']=='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
    assert result['requirements'][0]['outcome']=='INCOMPLETE'
    assert model.calls==calls and runner.calls==1


def test_run_has_one_process_owner_and_safe_resume_id(tmp_path):
    store=ReadinessStore(tmp_path)
    with pytest.raises(ValueError,match='run_already_active'):
        ReadinessStore(tmp_path,store.run_id)
    with pytest.raises(ValueError,match='unsafe_run_id'):
        ReadinessStore(tmp_path,'../escape')
    run_id=store.run_id;store.close()
    reopened=ReadinessStore(tmp_path,run_id);reopened.close()


def test_report_updates_preserving_previous_evidence(tmp_path):
    from ada.cli_gate_a import save_report
    save_report(tmp_path,{'state':'paused'})
    save_report(tmp_path,{'state':'complete'})
    assert json.loads((tmp_path/'report.json').read_text())=={'state':'complete'}
    assert len(list(tmp_path.glob('report-*.json')))==2



def test_abandoned_report_temporary_does_not_block_resume(tmp_path):
    from ada.cli_gate_a import save_report
    stale=tmp_path/'report.next';stale.write_text('interrupted partial report')
    save_report(tmp_path,{'state':'invalidated'})
    assert json.loads((tmp_path/'report.json').read_text())=={'state':'invalidated'}
    assert stale.read_text()=='interrupted partial report'
    assert len(list(tmp_path.glob('report-*.json')))==1


def test_discovery_contract_survives_recent_observation_window(tmp_path):
    from ada.agent.readiness import context
    source,runner,tools,store,model=setup(tmp_path)
    run(source,model,tools,store,{},offline_owner=True,pause_after=1)
    assert context(source,store.load())['state']['discovery'] is None
    run(source,model,tools,store,{},offline_owner=True,pause_after=5)
    envelope=context(source,store.load())
    assert envelope['state']['discovery']['sources']==source.catalog
    assert envelope['state']['discovery']['rules']==source.rules
    assert envelope['state']['discovery']['acceptance_catalog']==source.conditions
    assert all(e['tool']!='discover_sources' for e in envelope['observations'])
    observed={e['observation'].get('source') for e in envelope['observations'] if e['tool']=='inspect_source'}
    assert observed=={'orders','inventory','production'}
    assert envelope['state']['requirement_revision_mode']=='upsert_preserve_omitted'
    assert len(next(e for e in envelope['observations'] if e['observation'].get('source')=='orders')['observation']['rows'])==1
    assert len(next(e for e in store.load()['evidence'] if e['observation'].get('source')=='orders')['observation']['rows'])==6
    store.close()


def test_plan_contract_error_can_be_corrected_before_owner_call(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    class Corrected(Scripted):
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1])
            if n==10: assert envelope['state']['last_error']['tool']=='align_plan'
            raw,usage=super().propose(envelope,request_id if n<=9 else request_id.rsplit(':',1)[0]+':'+str(n-1),requirement_id)
            if n==9:
                data=json.loads(raw);data['parameters']['bindings']={'R1':['not-a-check']};raw=json.dumps(data)
            return raw,usage
    result=run(source,Corrected(source),tools,store,{},offline_owner=True)
    assert result['after']['passed'] and runner.calls==1
    assert store.load()['contract_errors']==1
    assert store.load()['alignments']==1
    store.close()


def test_short_refs_resolve_only_allocated_evidence_and_preserve_canonical_trace(tmp_path):
    from ada.agent.readiness import context,resolve_references
    from ada.domain.contracts import Action
    from ada.policies.readiness import check
    source,runner,tools,store,model=setup(tmp_path)
    run(source,model,tools,store,{},offline_owner=True,pause_after=3)
    state=store.load();env=context(source,state)
    assert [e['id'] for e in env['state']['known_evidence']]==['E1','E2','E3']
    action=resolve_references(Action('retrieve_evidence',{'evidence_id':'E2'},'recover context',['E3']),state)
    assert action.parameters['evidence_id']==state['evidence'][1]['id']
    assert action.evidence_ids==[state['evidence'][2]['id']]
    forged=resolve_references(Action('inspect_source',{'source':'orders','where':{}},'test',['E999']),state)
    assert check(forged,state)==(False,'unknown_evidence_reference')
    assert all(not e['id'].startswith('E') for e in state['evidence'])
    store.close()


def test_explicit_evidence_retrieval_delivers_all_bounded_rows(tmp_path):
    from dataclasses import replace
    from ada.agent.readiness import context
    from ada.adapters.readiness_model import ReadinessModel
    from ada.cli_gate_a import PLAN as current_plan
    from tests.unit.test_gate_a import config
    source,runner,tools,store,scripted=setup(tmp_path)
    run(source,scripted,tools,store,{},offline_owner=True,pause_after=3)
    original=store.load()['evidence'][-1]['observation']['rows']
    assert len(original)==6
    class Retrieve:
        def propose(self,*args):
            return json.dumps({'tool':'retrieve_evidence','parameters':{'evidence_id':'E3'},
                               'reason':'Inspect omitted rows','evidence_ids':['E3']}),{'offline':True}
    run(source,Retrieve(),tools,store,{},offline_owner=True,pause_after=4)
    envelope=context(source,store.load())
    retrieved=envelope['observations'][-1]
    assert retrieved['tool']=='retrieve_evidence'
    assert retrieved['observation']['rows']==original
    cfg=replace(config(),max_input_bytes=current_plan['max_input_bytes'],
                max_input_tokens=current_plan['max_input_tokens'])
    payload=ReadinessModel(cfg,None).project(envelope)
    from ada.adapters.catalog import canonical
    assert len(canonical(payload))+512<=cfg.max_input_tokens
    projected=json.loads(payload['messages'][1]['content'])['context']
    assert projected['observations'][-1]['observation']['rows']==original
    store.close()


def test_requirements_revised_before_alignment_and_history_retained(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    run(source,model,tools,store,{},offline_owner=True,pause_after=10)
    state=store.load()
    assert state['requirements_refined'] and state['approval']
    events=store.events()
    kinds=[e['kind'] for e in events]
    assert 'requirements_revised' in kinds
    assert kinds.index('requirements_revised')<kinds.index('approval')
    store.close()


@pytest.mark.parametrize('fixture',['twenty','actual_run9_eighteen'])
def test_twenty_requirement_context_and_sparse_revision_preserve_definitions(tmp_path,fixture):
    from dataclasses import replace
    from ada.adapters.readiness_model import ReadinessModel
    from ada.adapters.catalog import canonical
    from tests.unit.test_gate_a import config
    from ada.cli_gate_a import PLAN,APPROVED_VALIDATION_SCOPE
    source,runner,tools,store,scripted=setup(tmp_path)
    original=requirements()
    original += [dict(original[1],id=f'Additional{i}',description='测'*800) for i in range(18)]
    if fixture=='actual_run9_eighteen':
        # Replay existing model definitions only for offline interface regression;
        # no live API and no semantic-quality or formal E2E claim.
        receipt=json.loads((Path(__file__).resolve().parents[2]/'docs/reports/gate_a_run9_incomplete.json').read_text())
        original=[{k:v for k,v in r.items() if k!='version'} for r in receipt['requirements']]
    adapter=ReadinessModel(replace(config(),max_input_bytes=PLAN['max_input_bytes'],max_input_tokens=PLAN['max_input_tokens']),None)
    projected_bounds=[]
    class Checking:
        def propose(self,envelope,request_id,requirement_id):
            if envelope['state']['requirements']:
                expected={r['id']:r for r in original}
                for deep in envelope['state']['requirements']:
                    if deep['coverage']!='deep': continue
                    assert set(deep)==set(expected[deep['id']])
                    for field in set(deep)-{'information'}:
                        assert deep[field]==expected[deep['id']][field]
            before=canonical(envelope)
            payload=adapter.project(envelope)
            assert canonical(envelope)==before
            content=json.loads(payload['messages'][1]['content'])
            assert content['context']['state']['requirements']==envelope['state']['requirements']
            names=payload['response_format']['json_schema']['schema']['properties']['tool']['enum']
            assert set(content['tools'])==set(names)
            if 'refine_requirements' in names:
                assert 'requirement_item_contract' in content
            projected_bounds.append(len(canonical(payload))+512)
            assert len(canonical(payload))+512<=PLAN['max_input_tokens']
            raw,usage=scripted.propose(envelope,request_id,requirement_id)
            action=json.loads(raw)
            if action['tool']=='draft_requirements':action['parameters']['requirements']=original
            if action['tool']=='refine_requirements':action['parameters']['requirements']=[dict(r,information=r['information']+['observed operand']) for r in original if r['coverage']=='deep']
            if action['tool']=='align_plan':
                checks=[c['id'] for c in envelope['state']['discovery']['acceptance_catalog']['checks']]
                action['parameters']['bindings']={r['id']:checks for r in original if r['coverage']=='deep'}
            return json.dumps(action),usage
    result=run(source,Checking(),tools,store,{'validation_scope':APPROVED_VALIDATION_SCOPE},offline_owner=True)
    assert result['after'] and result['after']['passed'],result['stop_reason']
    assert len(projected_bounds)==13
    print(f'{fixture}: phases=13 max_payload_reservation={max(projected_bounds)} limit={PLAN["max_input_tokens"]}')
    state=store.load();assert len(state['requirements'])==len(original)
    for actual,expected in zip(state['requirements'],original):
        expected=dict(expected)
        if expected['coverage']=='deep':expected['information']=expected['information']+['observed operand']
        assert {k:v for k,v in actual.items() if k!='version'}==expected
    store.close()


def test_distinct_filters_profiles_and_joins_survive_context_window(tmp_path):
    from ada.agent.readiness import context
    source,runner,tools,store,model=setup(tmp_path)
    run(source,model,tools,store,{},offline_owner=True,pause_after=2)
    state=store.load()
    actions=[('inspect_source',{'source':'orders','where':{'id':'O1'}}),
             ('inspect_source',{'source':'orders','where':{'id':'O2'}}),
             ('profile_source',{'source':'orders','keys':['code','spec']}),
             ('test_relationship',{'source':'orders','target':'inventory','keys':['code'],'target_keys':['code']}),
             ('inspect_source',{'source':'quality','where':{}}),
             ('inspect_source',{'source':'dispatch','where':{}})]
    for n,(tool,p) in enumerate(actions):
        method={'inspect_source':source.inspect,'profile_source':source.profile,'test_relationship':source.relationship}[tool]
        state['evidence'].append({'id':f'extra{n}','tool':tool,'parameters':p,'observation':method(**p)})
    envelope=context(source,state)
    observations=envelope['observations']
    filters=[e['parameters']['where'] for e in observations if e['tool']=='inspect_source' and e['observation']['source']=='orders']
    assert filters==[{'id':'O1'},{'id':'O2'}]
    assert any(e['tool']=='profile_source' and 'distinct' in e['observation'] for e in observations)
    assert any(e['tool']=='test_relationship' and 'unmatched' in e['observation'] for e in observations)
    assert [e['parameters'] for e in envelope['state']['known_evidence'][-6:]]==[p for _,p in actions]
    store.close()


def test_owner_model_failure_retains_safe_category_and_never_enters_sandbox(tmp_path):
    from ada.adapters.cloud import ModelCallError
    source,runner,tools,store,model=setup(tmp_path)
    class FailedOwner:
        calls=0
        def propose(self,*args):
            self.calls+=1
            raise ModelCallError('format_repair_unverifiable_action')
    owner=FailedOwner();tools.owner_model=owner
    result=run(source,model,tools,store,{},offline_owner=False)
    assert result['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM'
    assert store.load()['last_error']=={'category':'TOOL_CONTRACT_OR_SYSTEM','tool':'align_plan','reason':'format_repair_unverifiable_action'}
    assert owner.calls==1 and runner.calls==0 and result['after'] is None
    store.close()


def test_read_requirement_survives_window_and_allows_cited_revision(tmp_path):
    source,runner,tools,store,scripted=setup(tmp_path)
    class Reading:
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1])
            if n==2:
                return json.dumps({'tool':'read_requirement','parameters':{'requirement_id':'R2'},'reason':'Read full definition before an explicit revision','evidence_ids':['E1']}),{'offline':True}
            raw,usage=scripted.propose(envelope,request_id.rsplit(':',1)[0]+':'+str(n-1 if n>2 else n),requirement_id)
            action=json.loads(raw)
            if action['tool']=='refine_requirements':
                reads=[e for e in envelope['observations'] if e['tool']=='read_requirement']
                assert len(reads)==1
                full=reads[0]['observation']['requirement']
                assert {k:v for k,v in full.items() if k!='version'}==requirements()[1]
                action['parameters']['requirements'][1]['information'].append('explicit newly required operand')
                action['evidence_ids'].append(reads[0]['id'])
            return json.dumps(action),usage
    result=run(source,Reading(),tools,store,{},offline_owner=True)
    assert result['after'] and result['after']['passed'],result['stop_reason']
    assert store.load()['requirements'][1]['information'][-1]=='explicit newly required operand'
    assert any(e['kind']=='requirements_revised' for e in store.events())
    store.close()


def test_full_draft_review_precedes_source_discovery_and_keeps_versions(tmp_path):
    from ada.adapters.readiness_schema import action_format
    source,runner,tools,store,scripted=setup(tmp_path)
    original=requirements();reviewed=[dict(r) for r in original]
    reviewed[1]=dict(reviewed[1],information=['Inputs for all compound operations, time/version and authority'])
    class Reviewing:
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1]);state=envelope['state']
            if n==1:
                assert state['phase']=='requirement_review' and state['discovery'] is None
                assert state['requirements']==original and not state['requirements_are_summaries']
                assert action_format(envelope)['json_schema']['schema']['properties']['tool']['enum']==['review_requirements']
                action={'tool':'review_requirements','parameters':{'requirements':reviewed},
                        'reason':'Compare every specification clause to full draft definitions','evidence_ids':['E1']}
                return json.dumps(action),{'offline':True}
            raw,usage=scripted.propose(envelope,request_id if n==0 else request_id.rsplit(':',1)[0]+':'+str(n-1),requirement_id)
            action=json.loads(raw)
            if action['tool']=='refine_requirements':action['parameters']['requirements']=[original[0]]
            return json.dumps(action),usage
    result=run(source,Reviewing(),tools,store,{'requirement_draft_review':True},offline_owner=True)
    state=store.load()
    assert result['after']['passed'] and runner.calls==1
    assert state['requirement_draft_reviewed'] and state['requirements_refined']
    assert state['requirements'][1]['information']==reviewed[1]['information']
    versions=[e['payload']['information'] for e in store.events() if e['kind']=='requirement' and e['payload']['id']=='R2']
    assert original[1]['information'] in versions and reviewed[1]['information'] in versions
    assert result['requirements'][0]['outcome']=='INCOMPLETE' # Model self-review is not acceptance.
    store.close()


@pytest.mark.parametrize('attack',['skip','drop','scope'])
def test_complete_draft_review_cannot_skip_or_drop_requirements(tmp_path,attack):
    source,runner,tools,store,scripted=setup(tmp_path)
    class BadReview:
        def propose(self,envelope,request_id,requirement_id):
            if envelope['state']['phase']!='requirement_review':
                return scripted.propose(envelope,request_id,requirement_id)
            rs=requirements()
            if attack=='drop':rs=rs[:1]
            elif attack=='scope':rs[1]['coverage']='deep'
            return json.dumps({'tool':'discover_sources' if attack=='skip' else 'review_requirements',
                'parameters':{} if attack=='skip' else {'requirements':rs},
                'reason':'Attempt invalid transition','evidence_ids':['E1']}),{'offline':True}
    result=run(source,BadReview(),tools,store,{'requirement_draft_review':True},offline_owner=True)
    assert not store.load()['discovered'] and runner.calls==0 and not result['after']
    assert len(store.load()['requirements'])==2 and not store.load().get('requirement_draft_reviewed')
    store.close()


def test_run13_context_regression_fits_new_reservation_without_losing_retrieval():
    import copy
    from dataclasses import replace
    from ada.adapters.readiness_model import ReadinessModel
    from ada.adapters.catalog import canonical
    from ada.agent.readiness import context
    from ada.cli_gate_a import PLAN,PLAN_V9
    from tests.unit.test_gate_a import config
    from ada.adapters.cloud import ModelCallError
    fixture=json.loads((Path(__file__).resolve().parents[2]/'tests/fixtures/gate_a_run13_context.json').read_text())
    before=canonical(fixture)
    old=ReadinessModel(replace(config(),max_input_bytes=PLAN_V9['max_input_bytes'],max_input_tokens=PLAN_V9['max_input_tokens']),None)
    with pytest.raises(ModelCallError,match='input_projection_too_large'):old.project(fixture)
    adapter=ReadinessModel(replace(config(),max_input_bytes=PLAN['max_input_bytes'],max_input_tokens=PLAN['max_input_tokens']),None)
    payload=adapter.project(fixture)
    assert len(canonical(payload))+512<=PLAN['max_input_tokens']
    projected=json.loads(payload['messages'][1]['content'])['context']
    assert projected['state']['requirements']==fixture['state']['requirements']
    assert projected['state']['discovery']==fixture['state']['discovery']
    for entry in fixture['observations']:
        if entry['tool']=='retrieve_evidence':
            assert next(e['observation'] for e in projected['observations'] if e['id']==entry['id'])==entry['observation']
    assert canonical(fixture)==before
    print('run13 bounded payload:',len(canonical(payload))+512)


@pytest.mark.parametrize('resume_mode',['normal','approved_quota','prepared','bad_approval','unknown_effect'])
def test_approved_execution_is_harness_owned_without_new_model_call(tmp_path,resume_mode):
    source,runner,tools,store,scripted=setup(tmp_path)
    manifest={'execute_approved_plan':True,'plan':{'max_proposals_per_run':23}}
    class NoExtraProposal:
        def propose(self,envelope,request_id,requirement_id):
            assert int(request_id.split(':')[-1])<10, 'Approved execution/report must not use another model call'
            return scripted.propose(envelope,request_id,requirement_id)
    model=NoExtraProposal()
    if resume_mode!='normal':
        paused=run(source,model,tools,store,manifest,offline_owner=True,pause_after=11 if resume_mode=='prepared' else 10)
        assert paused['stop_reason']=='PAUSED_CHECKPOINT'
        state=store.load()
        if resume_mode=='approved_quota':state['model_calls']=23
        if resume_mode=='bad_approval':state['approval']['source_version']='changed'
        if resume_mode=='unknown_effect':state['pending_effect']=True
        store.save(state);run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,manifest,offline_owner=True)
    if resume_mode in {'bad_approval','unknown_effect'}:
        assert runner.calls==0 and result['after'] is None
        if resume_mode=='unknown_effect':assert result['stop_reason']=='SYSTEM_BLOCKED_UNKNOWN_EFFECT'
    else:
        assert runner.calls==1 and result['after']['passed']
        assert result['stop_reason']=='DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING'
        assert result['requirements'][0]['data_check_outcome']=='FIXED'
        assert result['requirements'][0]['outcome']=='INCOMPLETE'
        actions=[e['payload'] for e in store.events() if e['kind']=='action']
        owned=[a['tool'] for a in actions if a.get('origin')=='harness']
        assert owned==['prepare_view','accept_requirements']
    store.close()


def test_clause_analysis_full_review_and_approved_execution_route(tmp_path):
    from ada.adapters.readiness_schema import action_format
    source,runner,tools,store,scripted=setup(tmp_path)
    class Analyzing:
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1]);state=envelope['state']
            if n in (1,2):
                assert state['requirements']==requirements() and state['discovery'] is None
                assert not state['requirements_are_summaries']
                tool='analyze_requirements' if n==1 else 'review_requirements'
                assert action_format(envelope)['json_schema']['schema']['properties']['tool']['enum']==[tool]
                if n==1:
                    p={'analyses':[{'clause_id':c['id'],'decisions_or_actions':['Identify operation'],
                        'necessary_inputs':['Authorized input records'], 'draft_gaps':[], 'unsupported_assumptions':[]}
                        for c in source.specification['clauses']]}
                else:
                    analysis=[e for e in envelope['observations'] if e['tool']=='analyze_requirements'][0]
                    assert analysis['observation']['model_candidate_analysis'] and not analysis['observation']['formal_acceptance']
                    p={'requirements':requirements()}
                return json.dumps({'tool':tool,'parameters':p,'reason':'Check source facts required by each operation','evidence_ids':['E1']}),{'offline':True}
            assert n<12
            return scripted.propose(envelope,request_id if n==0 else request_id.rsplit(':',1)[0]+':'+str(n-2),requirement_id)
    manifest={'requirement_analysis':True,'requirement_draft_review':True,'execute_approved_plan':True}
    result=run(source,Analyzing(),tools,store,manifest,offline_owner=True)
    assert result['after']['passed'] and runner.calls==1 and result['model_proposals']==12
    assert store.load()['requirement_analysis_done'] and store.load()['requirement_draft_reviewed']
    assert result['requirements'][0]['semantic_coverage']=='UNVERIFIED'
    store.close()


@pytest.mark.parametrize('attack',['skip','missing','duplicate','empty_inputs'])
def test_clause_analysis_cannot_skip_or_incompletely_cover_specification(tmp_path,attack):
    source,runner,tools,store,scripted=setup(tmp_path)
    class BadAnalysis:
        def propose(self,envelope,*args):
            if envelope['state']['phase']!='requirement_analysis':return scripted.propose(envelope,*args)
            values=[{'clause_id':c['id'],'decisions_or_actions':['Operation'],'necessary_inputs':['Fact'],
                     'draft_gaps':[],'unsupported_assumptions':[]} for c in source.specification['clauses']]
            if attack=='missing':values.pop()
            if attack=='duplicate':values[-1]=values[0]
            if attack=='empty_inputs':values[0]['necessary_inputs']=[]
            tool='discover_sources' if attack=='skip' else 'analyze_requirements'
            return json.dumps({'tool':tool,'parameters':{} if attack=='skip' else {'analyses':values},
                'reason':'Attempt incomplete analysis','evidence_ids':['E1']}),{'offline':True}
    result=run(source,BadAnalysis(),tools,store,{'requirement_analysis':True},offline_owner=True)
    assert not store.load()['discovered'] and not store.load().get('requirement_analysis_done')
    assert runner.calls==0 and result['after'] is None
    store.close()


@pytest.mark.parametrize('tamper_after_crash',[False,True])
@pytest.mark.parametrize('second_crash',[False,True])
def test_recover_after_acceptance_save_before_report_uses_no_model(tmp_path,tamper_after_crash,second_crash):
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'execute_approved_plan':True}
    original_save=store.save
    def crash_after_save(state):
        original_save(state)
        if state.get('phase')=='reporting' and state.get('acceptance') and not state.get('done'):
            raise RuntimeError('simulated crash after acceptance checkpoint persisted')
    store.save=crash_after_save
    with pytest.raises(RuntimeError,match='simulated crash'):
        run(source,model,tools,store,manifest,offline_owner=True)
    state=store.load();assert not state['done'] and state['acceptance']['passed']
    if tamper_after_crash:
        Path(state['artifact']['view_path']).write_text('invalid changed artifact')
    run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    class NoModel:
        def propose(self,*args):raise AssertionError('Persisted program acceptance must report without a model call')
    if second_crash:
        resume_save=store.save
        def crash_again(state):
            resume_save(state)
            if state.get('done') or state.get('acceptance_invalidated'):
                raise RuntimeError('second simulated crash')
        store.save=crash_again
        with pytest.raises(RuntimeError,match='second simulated crash'):
            run(source,NoModel(),tools,store,manifest,offline_owner=True)
        store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,NoModel(),tools,store,manifest,offline_owner=True)
    assert store.load()['done'] and runner.calls==1
    if tamper_after_crash:
        assert result['stop_reason']=='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
        assert result['requirements'][0]['data_check_outcome'] is None
    else:
        assert result['stop_reason']=='DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING'
        assert result['after']['passed']
    store.close()


@pytest.mark.parametrize('attack',['none','omit','stale_after_resume'])
def test_analysis_links_required_and_revalidated_across_refinement_resume(tmp_path,attack):
    from ada.adapters.readiness_schema import action_format
    source,runner,tools,store,scripted=setup(tmp_path)
    class Traced:
        def propose(self,envelope,request_id,requirement_id):
            n=int(request_id.split(':')[-1]);state=envelope['state']
            if state['phase']=='requirement_analysis':
                return json.dumps({'tool':'analyze_requirements','parameters':{'analyses':[
                    {'clause_id':c['id'],'decisions_or_actions':['Operation'],
                     'necessary_inputs':['required business facts'],'draft_gaps':[], 'unsupported_assumptions':[]}
                    for c in source.specification['clauses']]},'reason':'Identify necessary facts','evidence_ids':['E1']}),{'offline':True}
            if state['phase']=='requirement_review':
                schema=action_format(envelope)['json_schema']['schema']
                assert {'resolutions','exclusions'}<=set(schema['properties']['parameters']['required'])
                reqs=requirements()
                links=[{'analysis_id':x['id'],'requirement_id':next(r['id'] for r in reqs if x['clause_id'] in r['specification_refs']),
                        'quote':'required business facts'} for x in state['analysis_items']]
                if attack=='omit':links.pop()
                return json.dumps({'tool':'review_requirements','parameters':{'requirements':reqs,'resolutions':links,'exclusions':[]},
                    'reason':'Carry analysis to explicit definitions','evidence_ids':['E1']}),{'offline':True}
            raw,usage=scripted.propose(envelope,request_id if n==0 else request_id.rsplit(':',1)[0]+':'+str(n-2),requirement_id)
            a=json.loads(raw)
            if a['tool']=='refine_requirements':
                assert state['analysis_resolution']['structural_links_checked']
                a['parameters'].update(resolutions=[],exclusions=[])
                if attack=='stale_after_resume':a['parameters']['requirements'][0]['information']=['Changed condition loses old input']
            return json.dumps(a),usage
    manifest={'requirement_analysis':True,'requirement_draft_review':True,
              'requirement_traceability':True,'execute_approved_plan':True}
    if attack=='stale_after_resume':
        run(source,Traced(),tools,store,manifest,offline_owner=True,pause_after=10)
        run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,Traced(),tools,store,manifest,offline_owner=True)
    if attack=='none':
        assert runner.calls==1 and result['after']['passed']
        assert result['analysis_resolution']['structural_links_checked']
        assert not result['analysis_resolution']['semantic_acceptance']
        assert result['requirements'][0]['outcome']=='INCOMPLETE'
        assert len(result['analysis_resolution']['resolutions'])==8
    else:
        assert runner.calls==0 and result['after'] is None
        assert not store.load().get('requirements_refined')
        if attack=='omit':assert not store.load()['discovered']
        else:
            failures=[e['payload'] for e in store.events() if e['kind']=='execution' and not e['payload']['success']]
            assert any('quote_stale' in e.get('reason','') for e in failures)
            assert store.load()['requirements'][0]['information']==['required business facts']
    store.close()
