"""Host-only registration of an actually completed independent semantic review.

This module is deliberately absent from the model tool catalog. The operator must
observe the external reviewer task completing and inspect its report before
registering it. Hashes bind that evidence; they are not proof of semantic truth
and cannot defend against an operator who controls the host fabricating records.
"""
import json
from hashlib import sha256

from ada.adapters.catalog import digest
from ada.domain.acceptance_plan import (
    TrustedReview, acceptance_conditions, freeze_acceptance_plan,
    verify_acceptance_plan,
)


class ReviewIdentity:
    id = 'readiness-independent-review'
    version = 'v1'


def preparation_actions(events):
    """Keep pending/allowed/executed preparations; exclude explicitly denied proposals."""
    denied = {e['payload']['action_id'] for e in events if e['kind'] == 'gate'
              and e['payload'].get('allowed') is False}
    proceeded = {e['payload']['action_id'] for e in events
                 if e['kind'] == 'execution' or
                 (e['kind'] == 'gate' and e['payload'].get('allowed') is True)}
    return [e for e in events if e['kind'] == 'action'
            and e['payload'].get('tool') == 'prepare_view'
            and (e['id'] not in denied or e['id'] in proceeded)]


def _waiting(source,state):
    source.check_unchanged()
    if (not state or state.get('done') or state.get('pending_effect') or state.get('artifact')
        or state.get('stop_reason') != 'WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
        or not state.get('plan') or not state.get('approval')
        or not state['manifest'].get('independent_acceptance_required')):
        raise ValueError('review_checkpoint_required')
    if state['source_version'] != source.version:
        raise ValueError('review_source_changed')


def review_packet(source,state):
    """No hidden evaluator truth, raw source files, credentials or model reasoning."""
    _waiting(source,state)
    return {
        'run_manifest_sha256':digest(state['manifest']),
        'source_version':source.version,
        'specification':source.specification,
        'rules':source.rules,
        'checks':source.conditions,
        'requirements':state['requirements'],
        'analysis_items':state.get('analysis_items',[]),
        'analysis_resolution':state.get('analysis_resolution'),
        'execution_plan':state['plan'],
        'recovery_dispositions':state['plan'].get('recovery'),
        'conditions':acceptance_conditions(state['requirements']),
        'limitation':'Independent requirement and check-coverage review only; no data PASS authority.'}


def begin_review(source,store,candidate,task_id):
    """Register the exact candidate and external task identity before its review."""
    state=store.load();_waiting(source,state)
    if not isinstance(task_id,str) or not task_id.strip() or len(task_id)>200:
        raise ValueError('review_task_id')
    payload={'task_id':task_id,'candidate':candidate,'candidate_sha256':digest(candidate),
             'requirements_sha256':digest(state['requirements']),
             'execution_plan_id':state['plan']['id'],'source_version':source.version}
    prior=[e for e in store.events() if e['kind']=='independent_review_started'
           and e['payload']['task_id']==task_id]
    if prior:
        if len(prior)!=1 or digest(prior[0]['payload'])!=digest(payload):
            raise ValueError('review_task_reused')
        return prior[0]['id']
    return store.append(ReviewIdentity(),'independent_review_started',payload)


def complete_review(source,store,task_id,report_bytes,*,expected_report_sha256):
    """Operator attestation after observing a real independent review complete.

    A report by itself cannot be consumed by the runtime. It must match a
    previously registered task/candidate and be explicitly registered by the
    host operator, with the independently inspected raw report digest.
    """
    state=store.load();_waiting(source,state)
    if (not isinstance(report_bytes,bytes) or not 1<=len(report_bytes)<=1048576
            or sha256(report_bytes).hexdigest()!=expected_report_sha256):
        raise ValueError('review_report_hash')
    starts=[e for e in store.events() if e['kind']=='independent_review_started'
            and e['payload']['task_id']==task_id]
    if len(starts)!=1: raise ValueError('review_task_not_registered')
    start=starts[0]['payload']; candidate=start['candidate']
    if (start['requirements_sha256']!=digest(state['requirements']) or
            start['execution_plan_id']!=state['plan']['id'] or
            start['source_version']!=source.version):
        raise ValueError('review_checkpoint_changed')
    record=json.loads(report_bytes)
    if (not isinstance(record,dict) or record.get('task_id')!=task_id or
            record.get('candidate_sha256')!=digest(candidate) or
            record.get('reviewer_kind')!='independent_semantic_review' or
            record.get('decision') not in {'PASS','NOT_MET'} or
            not isinstance(record.get('findings'),list)):
        raise ValueError('review_report_contract')
    if record['decision']=='PASS' and record['findings']:
        raise ValueError('review_has_unresolved_findings')
    completed={'task_id':task_id,'started_event_id':starts[0]['id'],
        'candidate_sha256':digest(candidate),'report_sha256':expected_report_sha256,
        'report':record,'report_text':report_bytes.decode('utf-8'),'decision':record['decision'],
        'authority':'host_operator_attested_external_task_completion'}
    previous=[e for e in store.events() if e['kind']=='independent_review_registered'
              and e['payload']['task_id']==task_id]
    if previous:
        if len(previous)!=1 or digest(previous[0]['payload'])!=digest(completed):
            raise ValueError('review_completion_changed')
        return previous[0]['id']
    # Validate the entire binding before publishing a usable review receipt.
    if record['decision']=='PASS':
        freeze_acceptance_plan(source,state['requirements'],state['plan'],candidate,
            TrustedReview(task_id,expected_report_sha256,digest(candidate),'pre-registration'))
    return store.append(ReviewIdentity(),'independent_review_registered',completed)


def registered_acceptance_review(source,state,store):
    """Workflow callback. Only registered PASS reports can yield a frozen plan."""
    events=store.events()
    if not any(e['kind']=='independent_review_registered' for e in events): return None
    _waiting(source,state)
    starts={e['id']:e['payload'] for e in events if e['kind']=='independent_review_started'}
    for event in reversed(events):
        if event['kind']!='independent_review_registered': continue
        receipt=event['payload']
        start=starts.get(receipt['started_event_id'])
        if not start or receipt['task_id']!=start['task_id']:
            raise ValueError('review_registration_corrupt')
        if (start['requirements_sha256']!=digest(state['requirements']) or
                start['execution_plan_id']!=state['plan']['id'] or
                start['source_version']!=source.version):
            continue
        if receipt['decision']!='PASS': return None
        report=receipt['report']
        if (sha256(receipt['report_text'].encode()).hexdigest()!=receipt['report_sha256'] or
                digest(json.loads(receipt['report_text']))!=digest(report)):
            raise ValueError('review_registration_corrupt')
        if (report['decision']!='PASS' or report['findings'] or
                receipt['candidate_sha256']!=digest(start['candidate']) or
                report['candidate_sha256']!=receipt['candidate_sha256']):
            raise ValueError('review_registration_corrupt')
        trusted=TrustedReview(receipt['task_id'],receipt['report_sha256'],
                              receipt['candidate_sha256'],event['id'])
        frozen=freeze_acceptance_plan(source,state['requirements'],state['plan'],start['candidate'],trusted)
        verify_acceptance_plan(source,state['requirements'],state['plan'],frozen)
        return frozen
    return None


def verify_review_registration(source,state,events):
    """Verify the full host event chain on resume or independent external audit."""
    frozen=state.get('acceptance_plan')
    if not frozen: raise ValueError('acceptance_plan_registration_missing')
    verify_acceptance_plan(source,state['requirements'],state['plan'],frozen)
    receipt=frozen['review']
    matches=[(i,e) for i,e in enumerate(events) if e['id']==receipt['registration_event_id']
             and e['kind']=='independent_review_registered']
    if len(matches)!=1: raise ValueError('review_registration_missing')
    registered_index,event=matches[0];registered=event['payload']
    starts=[(i,e) for i,e in enumerate(events) if e['id']==registered.get('started_event_id')
            and e['kind']=='independent_review_started']
    if len(starts)!=1 or starts[0][0]>=registered_index:
        raise ValueError('review_registration_order')
    start=starts[0][1]['payload']
    frozen_events=[i for i,e in enumerate(events) if e['kind']=='acceptance_plan_frozen'
                   and digest(e['payload'])==digest(frozen)]
    if not frozen_events or min(frozen_events)<=registered_index:
        raise ValueError('review_freeze_order')
    if (start.get('task_id')!=receipt['task_id'] or registered.get('task_id')!=receipt['task_id'] or
            start.get('candidate_sha256')!=receipt['candidate_sha256'] or
            registered.get('candidate_sha256')!=receipt['candidate_sha256'] or
            digest(start.get('candidate'))!=digest(frozen['candidate']) or
            start.get('requirements_sha256')!=digest(state['requirements']) or
            start.get('execution_plan_id')!=state['plan']['id'] or
            start.get('source_version')!=source.version or
            registered.get('decision')!='PASS' or
            registered.get('authority')!='host_operator_attested_external_task_completion' or
            registered.get('report_sha256')!=receipt['report_sha256']):
        raise ValueError('review_registration_binding')
    raw=registered.get('report_text')
    if not isinstance(raw,str) or sha256(raw.encode()).hexdigest()!=receipt['report_sha256']:
        raise ValueError('review_registration_report_hash')
    report=json.loads(raw)
    if (digest(report)!=digest(registered.get('report')) or
            report.get('task_id')!=receipt['task_id'] or
            report.get('candidate_sha256')!=receipt['candidate_sha256'] or
            report.get('reviewer_kind')!='independent_semantic_review' or
            report.get('decision')!='PASS' or report.get('findings')!=[]):
        raise ValueError('review_registration_report')
