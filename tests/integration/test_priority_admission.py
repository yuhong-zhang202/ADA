"""Temporary SQLite and neutral scripted models; never semantic/business PASS."""
import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import CloudConfig
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import run
from ada.state import priority_admission as a
from ada.state import priority_delivery_runtime as r
from ada.state import priority_delivery_budget as p
from ada.state.readiness_store import ReadinessStore
from ada.tools.readiness import ReadinessTools
from scripts.plus_comparison_preflight import TwoClauseSlice
from scripts.relation_reasoning_preflight import FixtureModel,requirements
from tests.integration.test_gate_a_delivery import case
from tests.unit.test_priority_delivery_runtime import seeded,activate_fixture,register_interfaces,manifest,reserve


@pytest.fixture
def qualified(case,seeded,monkeypatch):
    ledger=activate_fixture(seeded);register_interfaces(ledger)
    source=TwoClauseSlice(case.source.original)
    source.rules=source.original.rules;source.conditions=source.original.conditions
    case.source=source;case.tools=ReadinessTools(source,None,knowledge=case.knowledge)
    case.manifest.pop('gate_a_delivery')
    case.manifest.update(manifest(ledger,p.QUALIFICATION))
    scripted=FixtureModel(source.specification,requirements(source.specification,2),case.knowledge,
                          contract_version='relation-reasoning-v2')
    cfg=r.expected_config(20000);cfg['provider_parameters']=tuple(tuple(x) for x in cfg['provider_parameters'])
    cfg=CloudConfig(**cfg);monkeypatch.setenv(cfg.credential_ref[4:],'OFFLINE-ONLY')
    class Transport:
        def post(self,config,payload):
            scripted.envelope=self.envelope
            value=json.loads(scripted.post(SimpleNamespace(model_id='fixture'),{})['choices'][0]['message']['content'])
            bound=json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
            for key in bound['action']:value.pop(key)
            for key in bound['parameters']:value['parameters'].pop(key)
            return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                'choices':[{'finish_reason':'stop','message':{'content':json.dumps(value)}}]}
    class Capturing(ReadinessModel):
        def project(self,envelope):
            self.transport.envelope=copy.deepcopy(envelope)
            return super().project(envelope)
    adapter=Capturing(cfg,Transport());adapter.interface_version='thin-contract-v1';adapter.bind_knowledge(case.knowledge)
    model=StageAccountedModel(adapter,ledger,case.store.run_id,lambda:None)
    ledger.register_run(case.store.run_id,case.manifest)
    result=run(source,model,case.tools,case.store,case.manifest)
    assert result['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    a.bind(ledger,case.store.run_id,source=source,store=case.store,model=model,knowledge=case.knowledge)
    return ledger,case


def reviews(ledger,*,decision='PASS',disputes=None,findings=None,unresolved=0):
    packet=a.qualification_packet(ledger)
    for task in ('fixture-review-one','fixture-review-two'):
        a.begin_review(ledger,task)
        report={'task_id':task,'candidate_sha256':packet['candidate_sha256'],
            'events_sha256':packet['events_sha256'],'packet_sha256':digest(packet),
            'reviewer_kind':'independent_semantic_review','decision':decision,'unresolved':unresolved,'findings':findings or [],
            'assessment':'Neutral software fixture; no semantic correctness claim.','disputes':disputes or []}
        raw=json.dumps(report).encode()
        a.complete_review(ledger,task,raw,expected_report_sha256=hashlib.sha256(raw).hexdigest())
    return packet


def test_real_candidate_raw_reviews_and_materials_admit_without_sending(qualified):
    ledger,case=qualified;before=ledger.usage();packet=reviews(ledger)
    r.record_admission(ledger,'qualification')
    r.register(ledger,manifest(ledger,p.FULL))
    assert ledger.usage()==before
    saved=json.loads(ledger.db.execute("SELECT body FROM priority_admissions WHERE kind='qualification'").fetchone()[0])
    assert saved['packet']['candidate']['requirements']==case.store.load()['requirements']
    assert len(saved['reviews'])==2 and all(v['report_text'] for v in saved['reviews'])
    assert saved['packet']==packet
    from ada.agent.readiness import context
    assert 'fixture-review-one' not in json.dumps(context(case.source,case.store.load()))


@pytest.mark.parametrize('variant',['no_reports','bare_summary','one_report','not_met','dispute','changed_candidate',
    'changed_raw_report','changed_source','missing_host_binding'])
def test_unproven_or_changed_qualification_cannot_admit(qualified,variant):
    ledger,case=qualified
    if variant=='bare_summary':
        with pytest.raises(ValueError,match='summary_not_evidence'):
            r.record_admission(ledger,'qualification',{'decision':'PASS','unresolved':0,'material_findings':0,
                'candidate_sha256':'a'*64,'independent_reviews':['b'*64,'c'*64]})
        return
    if variant!='no_reports':reviews(ledger,decision='NOT_MET' if variant=='not_met' else 'PASS',
                                    disputes=['unresolved review disagreement'] if variant=='dispute' else [])
    if variant=='one_report':
        event=[v for v in case.store.events() if v['kind']=='priority_review_completed'][-1]
        case.store.connection.execute('DELETE FROM events WHERE id=?',(event['id'],));case.store.connection.commit()
    elif variant=='changed_candidate':
        state=case.store.load();state['requirements'][0]['description']+=' changed';case.store.save(state)
    elif variant=='changed_raw_report':
        event=[v for v in case.store.events() if v['kind']=='priority_review_completed'][-1]
        payload=event['payload'];payload['report_text']+=' '
        case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(payload),event['id']));case.store.connection.commit()
    elif variant=='changed_source':case.source.specification['clauses'][0]['text']+=' changed'
    elif variant=='missing_host_binding':ledger._priority_admission_contexts={}
    before=ledger.usage()
    with pytest.raises(ValueError):r.record_admission(ledger,'qualification')
    with pytest.raises(ValueError):r.register(ledger,manifest(ledger,p.FULL))
    assert ledger.usage()==before


def test_registered_qualification_rechecks_original_evidence_before_full(qualified):
    ledger,case=qualified;reviews(ledger);r.record_admission(ledger,'qualification')
    state=case.store.load();state['requirements'][0]['description']+=' changed';case.store.save(state)
    with pytest.raises(ValueError):r.register(ledger,manifest(ledger,p.FULL))


def test_interfaces_bind_actual_requests_and_executed_host_checks(case,seeded,tmp_path):
    ledger=activate_fixture(seeded);stores=[];calls=[]
    cfg=r.expected_config(20000);cfg['provider_parameters']=tuple(tuple(x) for x in cfg['provider_parameters'])
    class Adapter(ReadinessModel):
        def project(self,envelope):return {'neutral':envelope}
    def check(action,envelope):
        calls.append(action.tool)
        return {'validator_version':'offline-neutral-contract-v1',
            'checks':['parsed_actual_action','matched_neutral_tool'],
            'errors':[] if action.tool=='inspect_source' else ['wrong tool']}
    try:
        for i,unit in enumerate(p.COMPATIBILITY):
            store=ReadinessStore(tmp_path/f'interface-{i}');stores.append(store)
            ledger.register_run(store.run_id,manifest(ledger,unit))
            role='planning_owner' if i==6 else 'ada';rid=store.run_id+(':owner:0' if i==6 else ':ada:0')
            envelope={'role':role,'state':{}}
            reserve(ledger,store.run_id,rid,role,payload={'neutral':envelope})
            raw=json.dumps({'tool':'inspect_source','parameters':{},'reason':'neutral','evidence_ids':[]})
            ledger.settle(rid,{'input_tokens':100,'output_tokens':50},600,raw)
            model=StageAccountedModel(Adapter(CloudConfig(**cfg),None),ledger,store.run_id,lambda:None)
            a.bind(ledger,store.run_id,source=case.source,store=store,model=model,interface_check=check)
            a.record_interface_check(ledger,store.run_id,envelope)
        with pytest.raises(ValueError,match='summary_not_evidence'):r.record_admission(ledger,'interfaces','a'*64)
        r.record_admission(ledger,'interfaces')
        r.register(ledger,manifest(ledger,p.QUALIFICATION));assert len(calls)>=21
        event=stores[0].events()[0];payload=event['payload'];payload['checks']['checks']=['made-up check']
        stores[0].connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(payload),event['id']));stores[0].connection.commit()
        with pytest.raises(ValueError,match='contract_not_verified'):
            r.register(ledger,manifest(ledger,p.QUALIFICATION))
    finally:
        for store in stores:store.close()


def reassess(ledger,task,*,decision='PASS',previous=None,basis=None):
    packet=a.qualification_packet(ledger)
    store=a._context(ledger,packet['run_id'])['store']
    original=next(e['payload'] for e in store.events() if e['kind']=='priority_review_completed'
                  and e['payload']['task_id']==task and e['payload']['revision']==0)
    previous=original['report_sha256'] if previous is None else previous
    old_report=json.loads(original['report_text'])
    issues={f'/{field}/{i}':item for field in ('findings','disputes')
            for i,item in enumerate(old_report[field])}
    if not issues:issues={'/assessment':old_report['assessment']}
    basis=basis if basis is not None else [{'report_sha256':original['report_sha256'],
        'path':path,'issue_sha256':digest(item),
        'resolution':'Rechecked this identified issue; neutral software fixture only.'} for path,item in issues.items()]
    a.begin_review(ledger,task,revision=1,previous_report_sha256=previous,revision_basis=basis)
    report={'task_id':task,'revision':1,'previous_report_sha256':previous,'revision_basis':basis,
        'candidate_sha256':packet['candidate_sha256'],'events_sha256':packet['events_sha256'],
        'packet_sha256':digest(packet),'reviewer_kind':'independent_semantic_review',
        'decision':decision,'unresolved':0,'findings':[],
        'assessment':'Bounded neutral reassessment; no claim of semantic correctness.','disputes':[]}
    raw=json.dumps(report).encode()
    a.complete_review(ledger,task,raw,expected_report_sha256=hashlib.sha256(raw).hexdigest())
    return raw


def test_bounded_reassessment_keeps_original_failures_and_selects_two_latest(qualified):
    ledger,case=qualified;reviews(ledger,decision='NOT_MET',findings=['first issue',{'id':'second','detail':'second issue'}],
        disputes=['unresolved review disagreement'],unresolved=3)
    initial=copy.deepcopy([e for e in case.store.events() if e['kind']=='priority_review_completed'])
    before=ledger.usage()
    reassess(ledger,'fixture-review-one')
    with pytest.raises(ValueError,match='not_met_or_disputed'):r.record_admission(ledger,'qualification')
    reassess(ledger,'fixture-review-two')
    r.record_admission(ledger,'qualification');r.register(ledger,manifest(ledger,p.FULL))
    evidence=a.qualification_evidence(ledger)
    assert len(evidence['reviews'])==4 and len(evidence['selected_review_sha256'])==2
    assert evidence['selected_review_sha256']==[v['report_sha256'] for v in evidence['reviews'][2:]]
    assert [e for e in case.store.events() if e['kind']=='priority_review_completed'][:2]==initial
    assert all(json.loads(v['report_text'])['decision']=='NOT_MET' for v in evidence['reviews'][:2])
    assert ledger.usage()==before


@pytest.mark.parametrize('variant',['third_reviewer','second_revision','wrong_previous','missing_basis',
    'invented_quote','wrong_packet','pending_revision','revision_still_not_met','changed_previous_raw'])
def test_bounded_reassessment_cannot_hide_failures_or_create_extra_attempts(qualified,variant):
    ledger,case=qualified;reviews(ledger,decision='NOT_MET',disputes=['unresolved review disagreement'])
    packet=a.qualification_packet(ledger)
    first=next(e['payload'] for e in case.store.events() if e['kind']=='priority_review_completed')
    before=ledger.usage()
    if variant=='third_reviewer':
        with pytest.raises(ValueError,match='two_original_reviewers'):a.begin_review(ledger,'third')
    elif variant=='second_revision':
        with pytest.raises(ValueError,match='revision_limit'):a.begin_review(ledger,'fixture-review-one',revision=2)
    elif variant=='wrong_previous':
        with pytest.raises(ValueError,match='previous_report'):reassess(ledger,'fixture-review-one',previous='0'*64)
    elif variant=='missing_basis':
        with pytest.raises(ValueError,match='basis_required'):reassess(ledger,'fixture-review-one',basis=[])
    elif variant=='invented_quote':
        with pytest.raises(ValueError,match='basis_required'):
            reassess(ledger,'fixture-review-one',basis=[{'report_sha256':first['report_sha256'],
                'quote':'this quote is absent','resolution':'claim'}])
    elif variant=='wrong_packet':
        raw=reassess(ledger,'fixture-review-one');report=json.loads(raw);report['packet_sha256']='0'*64
        changed=json.dumps(report).encode()
        with pytest.raises(ValueError,match='completion_changed'):
            a.complete_review(ledger,'fixture-review-one',changed,expected_report_sha256=hashlib.sha256(changed).hexdigest())
    elif variant=='pending_revision':
        reassess(ledger,'fixture-review-one');reassess(ledger,'fixture-review-two')
        last=[e for e in case.store.events() if e['kind']=='priority_review_completed'][-1]
        case.store.connection.execute('DELETE FROM events WHERE id=?',(last['id'],));case.store.connection.commit()
    elif variant=='revision_still_not_met':
        reassess(ledger,'fixture-review-one');reassess(ledger,'fixture-review-two',decision='NOT_MET')
    elif variant=='changed_previous_raw':
        reassess(ledger,'fixture-review-one');reassess(ledger,'fixture-review-two')
        event=next(e for e in case.store.events() if e['kind']=='priority_review_completed')
        changed=copy.deepcopy(event['payload']);changed['report_text']+=' '
        case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(changed),event['id']));case.store.connection.commit()
    with pytest.raises(ValueError):r.record_admission(ledger,'qualification')
    assert ledger.usage()==before


def test_unrelated_original_sentence_cannot_hide_own_findings(qualified):
    ledger,case=qualified
    reviews(ledger,decision='NOT_MET',findings=['unhandled first issue','unhandled second issue'],
            disputes=['unhandled disagreement'])
    first=next(e['payload'] for e in case.store.events() if e['kind']=='priority_review_completed')
    before=copy.deepcopy(case.store.events())
    with pytest.raises(ValueError,match='basis_required'):
        a.begin_review(ledger,'fixture-review-one',revision=1,
            previous_report_sha256=first['report_sha256'],revision_basis=[{
                'report_sha256':first['report_sha256'],'quote':'Neutral software fixture',
                'resolution':'Pretend every old issue is resolved without identifying it.'}])
    assert case.store.events()==before


@pytest.mark.parametrize('variant',['missing_one','other_reviewer','unrelated_assessment','duplicate_path',
    'unknown_path','changed_issue_hash','changed_issue_content','unlocated_unresolved','unlocated_extra_count'])
def test_revision_dispositions_require_all_own_original_issues(qualified,variant):
    ledger,case=qualified
    findings=[] if variant=='unlocated_unresolved' else ['first issue',{'detail':'second issue'}]
    disputes=[] if variant=='unlocated_unresolved' else ['third issue']
    count=1 if variant=='unlocated_unresolved' else 4 if variant=='unlocated_extra_count' else 3
    reviews(ledger,decision='NOT_MET',findings=findings,disputes=disputes,unresolved=count)
    reports=[e['payload'] for e in case.store.events() if e['kind']=='priority_review_completed']
    first=reports[0];report=json.loads(first['report_text'])
    issues={f'/{field}/{i}':item for field in ('findings','disputes') for i,item in enumerate(report[field])}
    if not issues:issues={'/assessment':report['assessment']}
    basis=[{'report_sha256':first['report_sha256'],'path':path,'issue_sha256':digest(item),
            'resolution':'Host reviewer records its item-specific resolution.'} for path,item in issues.items()]
    if variant=='missing_one':basis.pop()
    elif variant=='other_reviewer':basis[0]['report_sha256']=reports[1]['report_sha256']
    elif variant=='unrelated_assessment':basis=[{'report_sha256':first['report_sha256'],
        'path':'/assessment','issue_sha256':digest(report['assessment']),'resolution':'Ignore issue list.'}]
    elif variant=='duplicate_path':basis.append(copy.deepcopy(basis[0]))
    elif variant=='unknown_path':basis[0]['path']='/findings/99'
    elif variant=='changed_issue_hash':basis[0]['issue_sha256']=digest('different issue')
    elif variant=='changed_issue_content':
        event=next(e for e in case.store.events() if e['kind']=='priority_review_completed')
        changed=copy.deepcopy(event['payload']);raw=json.loads(changed['report_text'])
        raw['findings'][0]='changed original issue';changed['report_text']=json.dumps(raw)
        # Even a coherent new raw hash cannot reuse dispositions for the old issues.
        changed['report_sha256']=hashlib.sha256(changed['report_text'].encode()).hexdigest()
        case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(changed),event['id']));case.store.connection.commit()
    before=copy.deepcopy(case.store.events());usage=ledger.usage()
    with pytest.raises(ValueError):
        reassess(ledger,'fixture-review-one',previous=first['report_sha256'],basis=basis)
    assert case.store.events()==before and ledger.usage()==usage
    with pytest.raises(ValueError):r.record_admission(ledger,'qualification')


def test_overall_judgment_without_issue_lists_requires_assessment_disposition(qualified):
    ledger,case=qualified;reviews(ledger,decision='NOT_MET')
    reassess(ledger,'fixture-review-one');reassess(ledger,'fixture-review-two')
    evidence=a.qualification_evidence(ledger)
    for item in evidence['reviews'][2:]:
        basis=json.loads(item['report_text'])['revision_basis']
        assert [v['path'] for v in basis]==['/assessment']
    r.record_admission(ledger,'qualification')


@pytest.mark.parametrize('variant',['pass','not_met','disputed','missing_receipt','changed_summary','wrong_rubric','recheck','session_body','session_space','session_uppercase','session_reused'])
def test_host_only_reports_store_hashes_and_preserve_admission(qualified,monkeypatch,variant):
    """Real SQLite events, synthetic host reviews; no semantic/business claim."""
    ledger,case=qualified
    packet=a.qualification_packet(ledger)
    packet['host_rubric_sha256']='f'*64
    monkeypatch.setattr(a,'qualification_packet',lambda *args,**kwargs:copy.deepcopy(packet))
    private='PRIVATE_RUBRIC_OR_DIAGNOSTIC_BODY'
    originals={}
    def complete(task,decision,revision=0,basis=None,previous=None):
        a.begin_review(ledger,task,revision=revision,previous_report_sha256=previous,revision_basis=basis)
        report=dict(task_id=task,revision=revision,previous_report_sha256=previous,revision_basis=basis,
            packet_sha256=digest(packet),candidate_sha256=packet['candidate_sha256'],events_sha256=packet['events_sha256'],
            host_rubric_sha256='wrong' if variant=='wrong_rubric' else packet['host_rubric_sha256'],
            reviewer_kind='independent_semantic_review',decision=decision,unresolved=int(decision=='NOT_MET'),
            findings=[{'nested':{'rubric':private}}] if decision=='NOT_MET' else [],
            disputes=[private] if variant=='disputed' else [],assessment=private)
        raw=json.dumps(report).encode();checksum=hashlib.sha256(raw).hexdigest()
        receipt=dict(authority='host_operator_verified_native_review_input',task_id=task,revision=revision,
            packet_sha256=digest(packet),candidate_sha256=packet['candidate_sha256'],events_sha256=packet['events_sha256'],
            actual_rubric_sha256=packet['host_rubric_sha256'],report_sha256=checksum,
            previous_report_sha256=previous,revision_basis_sha256=digest(basis),
            report_summary_sha256=digest(a.review_projection(report)),
            session_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa'+('1' if task=='software-one' or variant=='session_reused' else '2'),actual_input_sha256='a'*64,session_journal_sha256='b'*64)
        if variant=='session_body':receipt['session_id']=private+'\n'
        if variant=='session_space':receipt['session_id']+=' '
        if variant=='session_uppercase':receipt['session_id']=receipt['session_id'].upper()
        event=a.complete_review(ledger,task,raw,expected_report_sha256=checksum,
            input_receipt=None if variant=='missing_receipt' else receipt)
        assert a.complete_review(ledger,task,raw,expected_report_sha256=checksum,input_receipt=receipt)==event
        return raw,checksum
    if variant in {'wrong_rubric','missing_receipt','session_body','session_space','session_uppercase'}:
        with pytest.raises(ValueError,match='review_rubric_changed|actual_input_receipt_required|summary_required'):
            complete('software-one','PASS')
        assert not any(e['kind']=='priority_review_completed' for e in case.store.events())
        return
    for task in ('software-one','software-two'):
        if task=='software-two' and variant=='session_reused':
            with pytest.raises(ValueError,match='session_changed_or_reused'):complete(task,'PASS')
            assert len([e for e in case.store.events() if e['kind']=='priority_review_completed'])==1
            return
        originals[task]=complete(task,'NOT_MET' if variant in {'not_met','recheck'} else 'PASS')
    if variant=='recheck':
        with pytest.raises(ValueError,match='not_met_or_disputed'):a.qualification_evidence(ledger)
        for task,(raw,checksum) in originals.items():
            basis=[dict(report_sha256=checksum,path='/findings/0',
                issue_sha256=digest(json.loads(raw)['findings'][0]),resolution=private)]
            complete(task,'PASS',revision=1,basis=basis,previous=checksum)
        assert len(a.qualification_evidence(ledger)['reviews'])==4
        with pytest.raises(ValueError,match='revision_limit'):
            a.begin_review(ledger,'software-one',revision=2)
    elif variant in {'not_met','disputed'}:
        with pytest.raises(ValueError,match='not_met_or_disputed'):a.qualification_evidence(ledger)
    else:assert len(a.qualification_evidence(ledger)['reviews'])==2
    events=case.store.events()
    assert private not in json.dumps(events)
    completed=[e for e in events if e['kind']=='priority_review_completed']
    assert all('report_text' not in e['payload'] for e in completed)
    assert completed[0]['payload']['report_sha256']==originals['software-one'][1]
    if variant=='changed_summary':
        for mutation in ('hash','extra','body','receipt'):
            changed=copy.deepcopy(events)
            item=next(e['payload'] for e in changed if e['kind']=='priority_review_completed')
            if mutation=='hash':item['report_summary']['assessment_sha256']='0'*64
            if mutation=='extra':item['report_summary']['rubric']=private
            if mutation=='body':item['report_text']=private
            if mutation=='receipt':item['input_receipt']['rubric']=private
            with pytest.raises(ValueError,match='actual_input_receipt_required|summary_required'):
                a._review_records(packet,changed)


def test_legacy_review_rejects_new_receipt_without_appending(qualified):
    ledger,case=qualified
    # Freeze uses the actual legacy packet; no original report has been written.
    a.qualification_packet(ledger)
    before=case.store.events()
    with pytest.raises(ValueError,match='input_receipt_not_supported'):
        a.complete_review(ledger,'legacy',b'{}',expected_report_sha256=hashlib.sha256(b'{}').hexdigest(),
                          input_receipt={'body':'PRIVATE_SCORING_BODY'})
    assert case.store.events()==before


@pytest.mark.parametrize('changed',[None,'source','permission','packet'])
def test_host_claim_rechecks_current_source_permission_and_candidate(qualified,tmp_path,monkeypatch,changed):
    """Real source/grants/replay; outer session and host-rubric identity use software fixtures."""
    from contextlib import contextmanager
    from ada import cli_gate_a_priority as entry, cli_gate_a
    from docs.audits import gate_a_source_edges_semantic_handoff as handoff
    ledger,case=qualified
    original_packet=a.qualification_packet
    def current_packet(*args,**kwargs):
        # Reuse the legacy software model candidate, but exercise the current
        # host-review record shape without bypassing source/grants/replay checks.
        return dict(original_packet(*args,**kwargs),host_rubric_sha256='f'*64)
    monkeypatch.setattr(a,'qualification_packet',current_packet)
    packet=a.qualification_packet(ledger)
    a.begin_review(ledger,'source-bound-review')
    before_events=copy.deepcopy(case.store.events());before_ledger=list(ledger.db.iterdump())
    claims=tmp_path/'host-claims';claims.mkdir(mode=0o700)
    monkeypatch.setattr(handoff,'HOST_REVIEW_DIRECTORY',claims)
    monkeypatch.setattr(handoff,'SELECTION_RUNS_DIRECTORY',case.store.directory.parent)
    monkeypatch.setattr(cli_gate_a,'shared_stage',lambda root:ledger.directory)
    @contextmanager
    def existing_context(root,stage,freeze,runs,**kwargs):
        assert stage==ledger.directory and freeze==handoff.SOURCE_EDGES_EXECUTION_FREEZE
        assert runs==case.store.directory.parent and not kwargs
        yield ledger,None,{p.QUALIFICATION:{'store':case.store}}
    monkeypatch.setattr(entry,'session',existing_context)
    if changed=='source':
        path=case.source.original.root/'specification.json'
        value=json.loads(path.read_bytes());value['clauses'][0]['text']+=' changed after registration'
        path.chmod(0o600)  # This is only the temporary software source fixture.
        path.write_text(json.dumps(value))
    if changed=='permission':
        grants=json.loads(case.knowledge.grants_path.read_bytes())
        for value in grants['documents'].values():value['cloud_roles']=[]
        case.knowledge.grants_path.write_text(json.dumps(grants))
    if changed=='packet':packet=copy.deepcopy(packet);packet['candidate_sha256']='0'*64
    if changed:
        with pytest.raises((ValueError,PermissionError),match='source_changed|knowledge_session_changed|current_candidate_changed'):
            handoff.claim_review(packet,'source-bound-review',None,None,b'software-only input')
        assert list(claims.iterdir())==[]
    else:
        claim=handoff.claim_review(packet,'source-bound-review',None,None,b'software-only input')
        assert json.loads(claim.read_text())['packet_sha256']==digest(packet)
    assert case.store.events()==before_events and list(ledger.db.iterdump())==before_ledger
