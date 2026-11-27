"""Host-only evidence behind priority admission; never model input or paid authority.

The operator attests external reviewer identity/completion. Code verifies original
requests, candidate/material bindings and unresolved findings. Legacy raw reports
remain readable; source-edges stores host-verified summaries and original hashes;
it cannot prove reviewer independence or semantic truth from two agreeing texts.
"""
import copy
import hashlib
import json
import re

from ada.adapters.catalog import digest
from ada.domain.contracts import Action
from ada.state import gate_a_delivery as delivery

VERSION='priority-admission-evidence-v1'


class Identity:
    id='priority-admission'
    version=VERSION


def bind(ledger,run_id,*,source,store,model,knowledge=None,interface_check=None):
    """Trusted host wiring only; no manifest/model-supplied callback or receipt."""
    from ada.adapters.readiness_model import StageAccountedModel
    if (not isinstance(model,StageAccountedModel) or model.ledger is not ledger
            or model.run_id!=run_id or store.run_id!=run_id):
        raise ValueError('priority_admission_host_binding_required')
    contexts=getattr(ledger,'_priority_admission_contexts',{})
    contexts[run_id]={'source':source,'store':store,'model':model,'knowledge':knowledge,
                      'interface_check':interface_check}
    ledger._priority_admission_contexts=contexts


def _context(ledger,run_id):
    value=getattr(ledger,'_priority_admission_contexts',{}).get(run_id)
    if value is None:raise ValueError('priority_admission_host_binding_required')
    value['source'].check_unchanged()
    if value['knowledge'] is not None:value['knowledge'].check_current()
    return value


def _materials(ctx):
    s=ctx['source']
    return {'source_version':s.version,'specification':s.specification,'rules':s.rules,
            'conditions':s.conditions}


def interface_packet(ledger):
    from ada.state import priority_delivery_runtime as runtime
    from ada.state import priority_delivery_budget as policy
    items=[]
    for entry in runtime.records(ledger):
        if entry['unit'] not in policy.COMPATIBILITY:continue
        ctx=_context(ledger,entry['run_id']);store=ctx['store']
        if ('bound_reference_recovery' in ledger.plan
                and entry['run_id']==policy.BOUND_PARENT.split(':')[0]):
            items.append(bound_interface_result(ledger,require_success=True))
            continue
        if len(entry['requests'])!=1:raise ValueError('priority_interface_single_result_required')
        rid=entry['requests'][0]['id'];row=ledger.request(rid)
        events=[e for e in store.events() if e['kind']=='priority_interface_checked']
        if len(events)!=1:raise ValueError('priority_interface_check_record_required')
        evidence=events[0]['payload'];envelope=evidence['envelope']
        original=ctx['model'].original_request_reader(rid,envelope)
        if original.get('offline_fixture') or any(original.get(k)!=row[k] for k in row):
            raise ValueError('priority_interface_original_request_changed')
        raw=original['host_interpretation']['raw'];action=Action.parse(json.loads(raw))
        check=ctx['interface_check']
        if not callable(check):raise ValueError('priority_interface_validator_required')
        # This executes the host's family-specific contract checker on the actual
        # expanded response; a supplied PASS/hash is never used as the result.
        result=check(action,copy.deepcopy(envelope))
        expected={'unit':entry['unit'],'request_id':rid,'request_sha256':digest(row),
            'envelope':envelope,'materials':_materials(ctx),'action_sha256':digest(vars(action)),
            'checks':result}
        if (not isinstance(result,dict) or set(result)!={'validator_version','checks','errors'}
                or not isinstance(result['validator_version'],str) or not result['validator_version']
                or not isinstance(result['checks'],list) or not result['checks']
                or any(not isinstance(v,str) or not v for v in result['checks'])
                or result['errors']!=[] or evidence!=expected):
            raise ValueError('priority_interface_contract_not_verified')
        items.append(dict(expected,event_id=events[0]['id']))
    if {v['unit'] for v in items}!=set(policy.COMPATIBILITY):
        raise ValueError('priority_interfaces_incomplete')
    return {'version':VERSION,'kind':'interfaces','items':items}


def record_interface_check(ledger,run_id,envelope):
    """Run the bound checker and preserve its actual result, even when it fails."""
    from ada.state import priority_delivery_runtime as runtime
    ctx=_context(ledger,run_id);manifest=runtime._manifest(ledger,run_id)
    rows=ledger.db.execute('SELECT id FROM requests WHERE run_id=? ORDER BY rowid',(run_id,)).fetchall()
    if len(rows)!=1 or not callable(ctx['interface_check']):raise ValueError('priority_interface_validator_required')
    rid=rows[0][0];row=ledger.request(rid)
    original=ctx['model'].original_request_reader(rid,envelope)
    action=Action.parse(json.loads(original['host_interpretation']['raw']))
    result=ctx['interface_check'](action,copy.deepcopy(envelope))
    payload={'unit':manifest['budget_window'],'request_id':rid,'request_sha256':digest(row),
        'envelope':copy.deepcopy(envelope),'materials':_materials(ctx),'action_sha256':digest(vars(action)),
        'checks':copy.deepcopy(result)}
    old=[e for e in ctx['store'].events() if e['kind']=='priority_interface_checked']
    if old:
        if len(old)!=1 or old[0]['payload']!=payload:raise ValueError('priority_interface_check_changed')
        return old[0]['id']
    return ctx['store'].append(Identity(),'priority_interface_checked',payload)


def bound_interface_result(ledger,*,require_success):
    """Recheck the unique real child; the original failed event stays untouched."""
    from ada.state import bound_reference_bridge as bridge
    from ada.state import priority_delivery_budget as policy
    from ada.state import priority_interface_recovery as recovery
    from ada.state.contract_repair_session import OUTCOME_KEY
    parent=policy.BOUND_PARENT;run_id=parent.split(':')[0];child_id=parent+':contract:1'
    ctx=_context(ledger,run_id);store=ctx['store'];events=store.events()
    bridge.verify_bridge(ledger,ledger.plan['bound_reference_recovery']['bridge'])
    case=ledger._bound_reference_contexts[policy.COMPATIBILITY[3]]['case']
    state=store.load();child=ledger.request(child_id)
    completed=[e for e in events if e['kind']=='priority_interface_recovery_checked']
    if state is None:
        if child or completed:raise ValueError('priority_bound_recovery_state_missing')
        if require_success:raise ValueError('priority_bound_recovery_not_complete')
        return None
    model=ctx['model'];model.model.bind_thin_request(parent)
    parent_payload=model.model.project(copy.deepcopy(case.envelope))
    parent_original=model.original_request_reader(parent,copy.deepcopy(case.envelope))
    parent_action=Action.parse(json.loads(parent_original['host_interpretation']['raw']))
    recovery.initialize(store,case,bridge.initialization_binding(ledger,case),ledger=ledger,
        original_payload=parent_payload,original_action=parent_action,verify_only=True)
    initialized=[e for e in events if e['kind']==recovery.EVENT_KIND]
    if OUTCOME_KEY not in state:
        if completed:raise ValueError('priority_bound_recovery_outcome_missing')
        if require_success:raise ValueError('priority_bound_recovery_not_complete')
        return None
    ids=[r[0] for r in ledger.db.execute('SELECT id FROM requests WHERE run_id=? ORDER BY rowid',(run_id,))]
    if ids!=[parent,child_id]:raise ValueError('priority_bound_recovery_extra_request')
    original=ctx['model'].original_request_reader(child_id,copy.deepcopy(case.envelope))
    if original.get('offline_fixture') or any(original.get(k)!=v for k,v in child.items()):
        raise ValueError('priority_bound_recovery_original_changed')
    action=Action.parse(json.loads(original['host_interpretation']['raw']))
    checked=case.check(action,copy.deepcopy(case.envelope))
    if checked['errors']:raise ValueError('priority_bound_recovery_full_check_failed')
    payload={'unit':policy.COMPATIBILITY[3],'request_id':child_id,'request_sha256':digest(child),
        'envelope':copy.deepcopy(case.envelope),'materials':_materials(ctx),
        'action_sha256':digest(vars(action)),'checks':checked,
        'original_failure_sha256':bridge.PINS[run_id]['event_sha256'],
        'initialization_sha256':digest(initialized[0]),'coordinator_outcome':copy.deepcopy(state[OUTCOME_KEY]),
        'formal_acceptance':False}
    if completed:
        if len(completed)!=1 or completed[0]['payload']!=payload:
            raise ValueError('priority_bound_recovery_check_changed')
        return dict(payload,event_id=completed[0]['id'])
    if require_success:raise ValueError('priority_bound_recovery_check_missing')
    return payload


def record_bound_interface_recovery(ledger):
    from ada.state import priority_delivery_budget as policy
    value=bound_interface_result(ledger,require_success=False)
    if value is None:raise ValueError('priority_bound_recovery_not_complete')
    if 'event_id' in value:return value['event_id']
    store=_context(ledger,policy.BOUND_PARENT.split(':')[0])['store']
    return store.append(Identity(),'priority_interface_recovery_checked',value)


def qualification_packet(ledger, *, read_only=False):
    from ada.state import priority_delivery_runtime as runtime
    from ada.state import priority_delivery_budget as policy
    entries=[v for v in runtime.records(ledger) if v['unit']==policy.QUALIFICATION]
    if len(entries)!=1:raise ValueError('priority_qualification_missing')
    run_id=entries[0]['run_id'];ctx=_context(ledger,run_id);store=ctx['store'];state=store.load()
    if (state.get('manifest')!=runtime._manifest(ledger,run_id)
            or state['manifest'].get('relation_reasoning') not in {'relation-reasoning-v2','relation-reasoning-v3'}
            or state['manifest'].get('validation_scope')!={'deep_clause_ids':['S1','S2']}
            or state['manifest'].get('reference_delivery',{}).get('arm')!='B'
            or getattr(ctx['model'].model,'interface_version',None)!='thin-contract-v1'
            or [v['id'] for v in ctx['source'].specification['clauses']]!=['S1','S2']
            or state.get('phase')!='relation_complete' or state.get('done') is not True
            or state.get('stop_reason')!='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
            or state.get('model_calls')!=(6 if state['manifest'].get('relation_reasoning')=='relation-reasoning-v3' else 5) or state.get('pending_effect') or state.get('action')):
        raise ValueError('priority_qualification_candidate_required')
    delivery._current(ctx['source'],state,ctx['knowledge'])
    events=store.events()
    evidence=delivery._replay(ctx['source'],state,events,ctx['model'].original_request_reader)
    if evidence!='stage_ledger_settled':raise ValueError('priority_qualification_real_ledger_required')
    candidate=delivery.candidate(ctx['source'],state)
    frozen=[e for e in events if e['kind']=='priority_candidate_frozen']
    count=events.index(frozen[0]) if frozen else len(events)
    packet={'version':VERSION,'kind':'qualification','run_id':run_id,'candidate':candidate,
        'candidate_sha256':digest(candidate),'materials':_materials(ctx),
        'method':state.get('method_reference'),'event_count':count,'events_sha256':digest(events[:count])}
    if 'incremental_successor' in ledger.plan:
        packet['host_rubric_sha256'] = ledger.plan['priority_policy']['incremental_successor']['qualification_rubric_sha256']
    elif 'plan_link_successor' in ledger.plan:
        packet['host_rubric_sha256'] = ledger.plan['priority_policy']['plan_link_successor']['qualification_rubric_sha256']
    elif 'source_edges_successor' in ledger.plan:
        packet['host_rubric_sha256'] = ledger.plan['priority_policy']['source_edges_successor']['qualification_rubric_sha256']
    if frozen and (len(frozen)!=1 or frozen[0]['payload']!=packet):
        raise ValueError('priority_qualification_frozen_candidate_changed')
    if not frozen:
        if read_only: raise ValueError('priority_candidate_freeze_required')
        store.append(Identity(),'priority_candidate_frozen',packet)
    return packet


def _revision(value):
    if type(value) is not int or value not in (0,1):
        raise ValueError('priority_review_revision_limit')
    return value


def _basis_projection(value):
    """Keep dispositions traceable without persisting evaluator prose."""
    if value is None:return None
    if not isinstance(value,list) or not value:raise ValueError('priority_review_revision_basis_required')
    result=[]
    for item in value:
        if (not isinstance(item,dict) or set(item)!={'report_sha256','path','issue_sha256','resolution'}
                or not isinstance(item['resolution'],str) or not item['resolution'].strip()):
            raise ValueError('priority_review_revision_basis_required')
        result.append({k:item[k] for k in ('report_sha256','path','issue_sha256')} |
                      {'resolution_sha256':digest(item['resolution'])})
    return result


def review_projection(report):
    """Deterministic host receipt: no findings, assessment or disposition text.

    The original report remains a separate host artifact identified by its raw
    SHA256. This projection is not a replacement original or a semantic grader.
    """
    delivery._report(report,report)
    if (not isinstance(report.get('assessment'),str) or not report['assessment'].strip()
            or not isinstance(report.get('disputes'),list)):
        raise ValueError('priority_review_materials_or_assessment_required')
    if set(report)-{'task_id','reviewer_kind','candidate_sha256','events_sha256',
            'packet_sha256','host_rubric_sha256','revision','previous_report_sha256',
            'revision_basis','decision','unresolved','findings','disputes','assessment'}:
        raise ValueError('priority_review_report_fields_changed')
    return {'decision':report['decision'],'unresolved':report['unresolved'],
        'findings_sha256':[digest(x) for x in report['findings']],
        'disputes_sha256':[digest(x) for x in report['disputes']],
        'assessment_sha256':digest(report['assessment'])}


def _basis(value,previous):
    """Every original issue needs a disposition; hashes do not prove its truth."""
    projected='report_summary' in previous
    if projected:
        report=previous['report_summary']
        issues={f'/{field}/{i}':item for field in ('findings','disputes')
                for i,item in enumerate(report[field+'_sha256'])}
        if not issues:issues={'/assessment':report['assessment_sha256']}
    else:
        report=json.loads(previous['report_text'])
        issues={f'/{field}/{i}':digest(item) for field in ('findings','disputes')
                for i,item in enumerate(report[field])}
        if not issues:issues={'/assessment':digest(report['assessment'])}
    issue_count=(len(report['findings_sha256'])+len(report['disputes_sha256']) if projected
                 else len(report['findings'])+len(report['disputes']))
    if report['unresolved']>issue_count:raise ValueError('priority_review_unlocated_unresolved')
    if not isinstance(value,list) or not value:raise ValueError('priority_review_revision_basis_required')
    seen=set()
    for item in value:
        resolution_key='resolution_sha256' if projected else 'resolution'
        if (not isinstance(item,dict)
                or set(item)!={'report_sha256','path','issue_sha256',resolution_key}
                or item['report_sha256']!=previous['report_sha256']
                or not isinstance(item['path'],str) or item['path'] not in issues or item['path'] in seen
                or item['issue_sha256']!=issues[item['path']]
                or (not _sha256(item[resolution_key]) if projected else
                    not isinstance(item[resolution_key],str) or not item[resolution_key].strip())):
            raise ValueError('priority_review_revision_basis_required')
        seen.add(item['path'])
    if seen!=set(issues):raise ValueError('priority_review_revision_basis_required')


def _sha256(value):
    return isinstance(value,str) and len(value)==64 and all(c in '0123456789abcdef' for c in value)


def _review_records(packet,events):
    """Validate all append-only originals/revisions, preserving failed reports."""
    starts={};completed={};reports=[];latest={};initial=[];tasks=set()
    for event in events:
        p=event['payload']
        if event['kind']=='priority_review_started':
            rev=_revision(p.get('revision',0));key=(p.get('task_id'),rev)
            if (key in starts or not isinstance(key[0],str) or not key[0].strip()
                    or p.get('packet_sha256')!=digest(packet)
                    or any(p.get(k)!=packet[k] for k in ('candidate_sha256','events_sha256'))):
                raise ValueError('priority_review_registration_corrupt')
            if 'host_rubric_sha256' in packet:
                if (set(p)!={'task_id','revision','candidate_sha256','events_sha256','packet_sha256',
                        'previous_report_sha256','revision_basis','revision_basis_sha256'}
                        or not _sha256(p['revision_basis_sha256'])
                        or (rev==0 and p['revision_basis_sha256']!=digest(None))):
                    raise ValueError('priority_review_registration_corrupt')
            if rev==0:
                if len(tasks)>=2 or p.get('previous_report_sha256') is not None or p.get('revision_basis') is not None:
                    raise ValueError('priority_two_original_reviewers_only')
                tasks.add(key[0])
            else:
                previous=completed.get((key[0],0))
                if (len(initial)!=2 or not previous
                        or p.get('previous_report_sha256')!=previous['report_sha256']):
                    raise ValueError('priority_review_previous_report_required')
                _basis(p.get('revision_basis'),previous)
            starts[key]=event
        elif event['kind']=='priority_review_completed':
            rev=_revision(p.get('revision',0));key=(p.get('task_id'),rev);start=starts.get(key)
            if (not start or key in completed or p.get('started_event_id')!=start['id']
                    or p.get('authority')!='host_operator_attested_external_task_completion'
                    or p.get('packet_sha256')!=digest(packet)):
                raise ValueError('priority_review_registration_corrupt')
            if 'host_rubric_sha256' not in packet:
                if hashlib.sha256(p.get('report_text','').encode()).hexdigest()!=p.get('report_sha256'):
                    raise ValueError('priority_review_registration_corrupt')
                report=json.loads(p['report_text']);delivery._report(report,start['payload'])
                if (report.get('packet_sha256')!=digest(packet) or _revision(report.get('revision',0))!=rev
                        or not isinstance(report.get('assessment'),str) or not report['assessment'].strip()
                        or not isinstance(report.get('disputes'),list)
                        or report.get('previous_report_sha256')!=start['payload'].get('previous_report_sha256')
                        or report.get('revision_basis')!=start['payload'].get('revision_basis')):
                    raise ValueError('priority_review_materials_or_assessment_required')
            else:
                report=p.get('report_summary')
                if (set(p)!={'task_id','revision','started_event_id','packet_sha256',
                        'report_summary','report_sha256','authority','input_receipt'}
                        or not _sha256(p['report_sha256']) or not isinstance(report,dict)
                        or set(report)!={'decision','unresolved','findings_sha256','disputes_sha256','assessment_sha256'}
                        or report['decision'] not in ('PASS','NOT_MET')
                        or type(report['unresolved']) is not int or report['unresolved']<0
                        or not _sha256(report['assessment_sha256'])
                        or any(not isinstance(report[k],list) or any(not _sha256(x) for x in report[k])
                            for k in ('findings_sha256','disputes_sha256'))
                        or (report['decision']=='PASS' and (report['unresolved'] or report['findings_sha256']))):
                    raise ValueError('priority_review_summary_required')
                receipt=p.get('input_receipt')
                expected={'authority':'host_operator_verified_native_review_input',
                    'task_id':key[0], 'revision':rev, 'packet_sha256':digest(packet),
                    'candidate_sha256':packet['candidate_sha256'], 'events_sha256':packet['events_sha256'],
                    'actual_rubric_sha256':packet['host_rubric_sha256'], 'report_sha256':p['report_sha256'],
                    'previous_report_sha256':start['payload'].get('previous_report_sha256'),
                    'revision_basis_sha256':start['payload']['revision_basis_sha256'],
                    'report_summary_sha256':digest(report)}
                if (not isinstance(receipt,dict)
                        or set(receipt) != set(expected) | {'session_id','actual_input_sha256','session_journal_sha256'}
                        or any(receipt.get(k)!=v for k,v in expected.items())
                        or not isinstance(receipt.get('session_id'),str)
                        or re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',receipt['session_id']) is None
                        or any(not isinstance(receipt.get(k),str) or len(receipt[k])!=64
                            or any(c not in '0123456789abcdef' for c in receipt[k])
                            for k in ('actual_input_sha256','session_journal_sha256'))):
                    raise ValueError('priority_review_actual_input_receipt_required')
                # The trusted host verifies native input; ADA stores only hashes,
                # never rubric/session contents. Original reviewers are distinct;
                # a follow-up belongs to the same original native session.
                prior=completed.get((key[0],0))
                if ((rev==1 and receipt['session_id']!=prior['input_receipt']['session_id'])
                        or (rev==0 and any(receipt['session_id']==v['input_receipt']['session_id'] for v in initial))):
                    raise ValueError('priority_review_session_changed_or_reused')
            completed[key]=p;reports.append(copy.deepcopy(p));latest[key[0]]=p
            if rev==0:initial.append(p)
    return reports,latest,set(starts)-set(completed)


def begin_review(ledger,task_id,*,revision=0,previous_report_sha256=None,revision_basis=None):
    packet=qualification_packet(ledger);revision=_revision(revision)
    if not isinstance(task_id,str) or not task_id.strip() or len(task_id)>200:
        raise ValueError('priority_review_task_id')
    store=_context(ledger,packet['run_id'])['store'];events=store.events()
    payload={'task_id':task_id,'revision':revision,'candidate_sha256':packet['candidate_sha256'],
             'events_sha256':packet['events_sha256'],'packet_sha256':digest(packet),
             'previous_report_sha256':previous_report_sha256,'revision_basis':copy.deepcopy(revision_basis)}
    if 'host_rubric_sha256' in packet:
        payload['revision_basis_sha256']=digest(revision_basis)
        payload['revision_basis']=_basis_projection(revision_basis)
    old=[e for e in events if e['kind']=='priority_review_started'
         and e['payload']['task_id']==task_id and e['payload'].get('revision',0)==revision]
    if old:
        if len(old)!=1 or old[0]['payload']!=payload:raise ValueError('priority_review_task_reused')
        return old[0]['id']
    # Check the prospective event through exactly the same chain validator used
    # at consumption; no unbounded retries or silent replacement of old reports.
    _review_records(packet,events+[{'id':'prospective-start','kind':'priority_review_started','payload':payload}])
    if ledger.db.execute("SELECT 1 FROM priority_admissions WHERE kind='qualification'").fetchone():
        raise ValueError('priority_admitted_review_is_immutable')
    return store.append(Identity(),'priority_review_started',payload)


def complete_review(ledger,task_id,report_bytes,*,expected_report_sha256,input_receipt=None):
    packet=qualification_packet(ledger);store=_context(ledger,packet['run_id'])['store']
    if input_receipt is not None and 'host_rubric_sha256' not in packet:
        raise ValueError('priority_review_input_receipt_not_supported')
    if (not isinstance(report_bytes,bytes) or not 1<=len(report_bytes)<=1048576
            or hashlib.sha256(report_bytes).hexdigest()!=expected_report_sha256):
        raise ValueError('priority_review_raw_report_required')
    report=json.loads(report_bytes);revision=_revision(report.get('revision',0));events=store.events()
    starts=[e for e in events if e['kind']=='priority_review_started' and e['payload']['task_id']==task_id
            and e['payload'].get('revision',0)==revision]
    if len(starts)!=1:raise ValueError('priority_review_start_missing_or_changed')
    payload={'task_id':task_id,'revision':revision,'started_event_id':starts[0]['id'],'packet_sha256':digest(packet),
        'report_text':report_bytes.decode(),'report_sha256':expected_report_sha256,
        'authority':'host_operator_attested_external_task_completion'}
    if 'host_rubric_sha256' in packet:
        registered=starts[0]['payload']
        delivery._report(report,registered)
        if (report.get('packet_sha256')!=digest(packet)
                or report.get('previous_report_sha256')!=registered.get('previous_report_sha256')
                or digest(report.get('revision_basis'))!=registered['revision_basis_sha256']
                or _basis_projection(report.get('revision_basis'))!=registered['revision_basis']):
            raise ValueError('priority_review_materials_or_assessment_required')
        if report.get('host_rubric_sha256')!=packet['host_rubric_sha256']:
            raise ValueError('priority_review_rubric_changed')
        payload.pop('report_text')
        payload['report_summary']=review_projection(report)
    if input_receipt is not None:payload['input_receipt']=copy.deepcopy(input_receipt)
    old=[e for e in events if e['kind']=='priority_review_completed' and e['payload']['task_id']==task_id
         and e['payload'].get('revision',0)==revision]
    if old:
        if len(old)!=1 or old[0]['payload']!=payload:raise ValueError('priority_review_completion_changed')
        _review_records(packet,events)
        return old[0]['id']
    _review_records(packet,events+[{'id':'prospective-complete','kind':'priority_review_completed','payload':payload}])
    return store.append(Identity(),'priority_review_completed',payload)


def qualification_evidence(ledger):
    packet=qualification_packet(ledger);events=_context(ledger,packet['run_id'])['store'].events()
    reports,latest,pending=_review_records(packet,events)
    if len(latest)!=2 or pending:raise ValueError('priority_two_independent_reviews_required')
    for item in latest.values():
        report=item.get('report_summary') or json.loads(item['report_text'])
        findings=report['findings_sha256'] if 'report_summary' in item else report['findings']
        disputes=report['disputes_sha256'] if 'report_summary' in item else report['disputes']
        if (report['decision']!='PASS' or findings or report['unresolved']!=0 or disputes):
            raise ValueError('priority_review_not_met_or_disputed')
    return {'version':VERSION,'kind':'qualification','packet':packet,'reviews':reports,
            'selected_review_sha256':[item['report_sha256'] for item in latest.values()]}


def evidence(ledger,kind):
    if kind=='interfaces':return interface_packet(ledger)
    if kind=='qualification':return qualification_evidence(ledger)
    raise ValueError('priority_admission_kind_invalid')


def summary(record):
    if record['kind']=='interfaces':return digest(record)
    return {'decision':'PASS','unresolved':0,'material_findings':0,
        'candidate_sha256':record['packet']['candidate_sha256'],
        'independent_reviews':record['selected_review_sha256']}
