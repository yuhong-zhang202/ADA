"""Host-attested pre-approval recovery review, never a model tool or data PASS.

The host operator registers an external task and independently inspected report.
As with the acceptance registry, hashes bind provenance; they do not establish
semantic truth or defend against a compromised host operator.
"""
import json
import re
from hashlib import sha256
from ada.adapters.catalog import canonical,digest

VERSION='requirement-recovery-v1'
WAITING='WAITING_INDEPENDENT_RECOVERY_REVIEW'
OBSERVED={'inspect_source','profile_source','test_relationship','clarify_rules','read_knowledge'}
STATUSES={'INVESTIGATING','BLOCKED','DEFERRED','UNVERIFIED'}


class Identity:
    id='readiness-recovery-review'
    version=VERSION


def require(value,reason):
    if not value:raise ValueError(reason)


def enabled(state):
    return state.get('manifest',{}).get('recovery_review')==VERSION


def waiting(source,state):
    source.check_unchanged()
    require(enabled(state) and state.get('stop_reason')==WAITING and not state.get('done')
            and not state.get('pending_effect') and not state.get('artifact')
            and not state.get('approval') and state.get('recovery_request')
            and state['source_version']==source.version,'recovery_checkpoint_required')


def packet(source,state):
    waiting(source,state)
    return {'version':VERSION,'manifest_sha256':digest(state['manifest']),
            'requirements':state['requirements'],'source_version':source.version,
            'specification':source.specification,'rules':source.rules,'checks':source.conditions,
            'proposal':state['recovery_request'],'evidence':state['evidence'],
            'limitation':'Review definitions, factual holds, and independence of the exact proposed repair. No data PASS authority.'}


def begin(source,store,task_id):
    state=store.load();candidate=packet(source,state)
    require(isinstance(task_id,str) and 1<=len(task_id)<=200,'recovery_task_id')
    require(not any(e['kind']=='recovery_review_started' and e['payload']['task_id']==task_id
                    for e in store.events()),'recovery_task_reused')
    return store.append(Identity(),'recovery_review_started',{
        'task_id':task_id,'candidate':candidate,'candidate_sha256':digest(candidate)})


def authorize_deferral(source,store,authorization):
    """Host operator records a specific owner decision, not reviewer permission.

The operator must have observed the real human authorization. A URL/hash alone
is not authentication. This API is deliberately absent from the runtime tools.
"""
    state=store.load();waiting(source,state)
    fields={'requirement_versions','reason','authority_ref','authority_sha256','removes_from_gate_a'}
    require(isinstance(authorization,dict) and set(authorization)==fields,'deferral_authorization_contract')
    versions={r['id']:r['version'] for r in state['requirements']}
    selected=authorization['requirement_versions']
    require(isinstance(selected,dict) and selected and all(versions.get(k)==v for k,v in selected.items())
            and authorization['removes_from_gate_a'] is False,'deferral_scope_changed')
    require(all(isinstance(authorization[k],str) and authorization[k].strip()
                for k in ('reason','authority_ref','authority_sha256'))
            and re.fullmatch('[a-f0-9]{64}',authorization['authority_sha256']),'deferral_authority_required')
    return store.append(Identity(),'deferral_authorized',dict(authorization,
        authority='host_operator_attested_owner_decision',source_version=source.version,
        requirements_sha256=digest(state['requirements'])))


def _same_context(source,state,candidate):
    source.check_unchanged()
    require(candidate['manifest_sha256']==digest(state['manifest'])
            and candidate['requirements']==state['requirements']
            and candidate['source_version']==state['source_version']==source.version
            and candidate['rules']==source.rules and candidate['checks']==source.conditions
            and candidate['specification']==source.specification
            and candidate['proposal']==state.get('recovery_request'), 'recovery_context_changed')
    # New execution observations may follow the frozen prefix, never replace it.
    require(state['evidence'][:len(candidate['evidence'])]==candidate['evidence'],
            'recovery_evidence_changed')


def verify_observations(candidate,events):
    """Only completed, permitted tool executions may support a factual hold."""
    indexed={e['id']:(i,e) for i,e in enumerate(events)}
    for evidence in candidate['evidence']:
        if evidence['tool'] not in OBSERVED:continue
        require(evidence['id'] in indexed,'recovery_evidence_event_missing')
        ep,event=indexed[evidence['id']];p=event['payload']
        require(event['kind']=='evidence' and p.get('source_version')==candidate['source_version']
                and {k:v for k,v in p.items() if k not in {'execution_id','source_version'}}
                    =={k:v for k,v in evidence.items() if k!='id'},'recovery_evidence_event_changed')
        xp,execution=indexed.get(p.get('execution_id'),(-1,{}))
        x=execution.get('payload',{})
        gp,gate=indexed.get(x.get('gate_id'),(-1,{}));g=gate.get('payload',{})
        ap,action=indexed.get(x.get('action_id'),(-1,{}));a=action.get('payload',{})
        require(0<=ap<gp<xp<ep and execution.get('kind')=='execution'
                and x.get('success') is True and x.get('tool')==evidence['tool']
                and gate.get('kind')=='gate' and g.get('allowed') is True
                and g.get('action_id')==x.get('action_id') and action.get('kind')=='action'
                and a.get('tool')==evidence['tool'],'recovery_evidence_execution_invalid')


def validate_report(source,state,candidate,record,events):
    _same_context(source,state,candidate)
    verify_observations(candidate,events)
    require(isinstance(record,dict) and set(record)=={
        'task_id','candidate_sha256','reviewer_kind','decision','definitions_complete',
        'findings','dispositions','repair_requirement_ids','noninterference'},'recovery_report_contract')
    require(record['candidate_sha256']==digest(candidate)
            and record['reviewer_kind']=='independent_recovery_review'
            and record['decision'] in {'ALLOW_LOCAL_REPAIR','NOT_MET'}
            and type(record['definitions_complete']) is bool
            and isinstance(record['findings'],list),'recovery_report_contract')
    if record['decision']=='NOT_MET':return
    require(record['definitions_complete'] and record['findings']==[], 'recovery_semantic_findings_unresolved')
    reqs={r['id']:r for r in state['requirements']}
    repair=record['repair_requirement_ids']
    require(isinstance(repair,list) and repair and len(repair)==len(set(repair))
            and all(k in reqs and reqs[k]['coverage']=='deep' for k in repair),'recovery_repair_scope')
    closure=set(repair)
    while True:
        extra={k for rid in closure for k in reqs[rid]['dependencies']}
        require(extra<=set(reqs),'recovery_dangling_dependency')
        if extra<=closure:break
        closure|=extra
    unresolved=candidate['proposal']['parameters']['unresolved']
    require(isinstance(unresolved,list) and unresolved and all(isinstance(x,str) and x.strip() for x in unresolved)
            and len(set(unresolved))==len(unresolved),'recovery_uncertainty_contract')
    observed={e['id'] for e in candidate['evidence'] if e['tool'] in OBSERVED}
    def evidence(refs):
        require(isinstance(refs,list) and refs and all(isinstance(x,str) for x in refs)
                and set(refs)<=observed,'recovery_observed_basis_required')
    decisions=record['dispositions'];independence=record['noninterference']
    require(isinstance(decisions,list) and len(decisions)==len(unresolved)
            and {d.get('uncertainty') for d in decisions if isinstance(d,dict)}==set(unresolved),
            'recovery_disposition_coverage')
    require(isinstance(independence,list) and len(independence)==len(unresolved)
            and {d.get('uncertainty') for d in independence if isinstance(d,dict)}==set(unresolved),
            'recovery_noninterference_coverage')
    for d in decisions:
        require(set(d)=={'uncertainty','requirement_ids','status','cause','evidence_ids',
                         'alternatives_exhausted','reason','deferral_event_id'},'recovery_disposition_contract')
        affected=d['requirement_ids']
        require(isinstance(affected,list) and affected and all(isinstance(k,str) and k in reqs for k in affected)
                and len(affected)==len(set(affected)) and not set(affected)&closure,'recovery_dependency_unresolved')
        require(d['status'] in STATUSES and isinstance(d['reason'],str) and d['reason'].strip()
                and type(d['alternatives_exhausted']) is bool,'recovery_disposition_contract')
        evidence(d['evidence_ids'])
        if d['status']=='BLOCKED':
            require(d['cause'] in {'data_unavailable','access_denied','system_unavailable'}
                    and d['alternatives_exhausted'],'recovery_blocker_not_established')
        elif d['status']=='UNVERIFIED':require(d['cause']=='validation_missing','recovery_unverified_cause')
        elif d['status']=='INVESTIGATING':require(d['cause']=='pending_investigation','recovery_pending_cause')
        else:
            require(d['cause']=='authorized_deferral','recovery_deferral_cause')
            authorizations=[e['payload'] for e in events if e['kind']=='deferral_authorized'
                            and e['id']==d['deferral_event_id']]
            require(len(authorizations)==1,'recovery_deferral_not_authorized')
            a=authorizations[0]
            require(a['authority']=='host_operator_attested_owner_decision'
                    and a['source_version']==source.version and a['removes_from_gate_a'] is False
                    and a['requirements_sha256']==digest(state['requirements'])
                    and all(a['requirement_versions'].get(k)==reqs[k]['version'] for k in affected),
                    'recovery_deferral_authorization_stale')
        if d['status']!='DEFERRED':require(d['deferral_event_id'] is None,'recovery_unexpected_deferral')
    for entry in independence:
        require(set(entry)=={'uncertainty','does_not_affect_repair','evidence_ids','reason'}
                and entry['does_not_affect_repair'] is True
                and isinstance(entry['reason'],str) and entry['reason'].strip(),'recovery_noninterference_not_established')
        evidence(entry['evidence_ids'])


def complete(source,store,task_id,report_bytes,expected_sha256):
    state=store.load();waiting(source,state)
    require(isinstance(report_bytes,bytes) and 1<=len(report_bytes)<=1048576
            and sha256(report_bytes).hexdigest()==expected_sha256,'recovery_report_hash')
    events=store.events();starts=[e for e in events if e['kind']=='recovery_review_started'
                                 and e['payload']['task_id']==task_id]
    require(len(starts)==1 and not any(e['kind']=='recovery_review_registered'
            and e['payload']['task_id']==task_id for e in events),'recovery_task_registration')
    start=starts[0];record=json.loads(report_bytes)
    require(record.get('task_id')==task_id,'recovery_task_mismatch')
    validate_report(source,state,start['payload']['candidate'],record,events)
    return store.append(Identity(),'recovery_review_registered',{
        'task_id':task_id,'started_event_id':start['id'],'candidate_sha256':start['payload']['candidate_sha256'],
        'report_sha256':expected_sha256,'report_text':report_bytes.decode(),
        'authority':'host_operator_attested_external_task_completion'})


def registered(source,state,store):
    """Verify host receipts on every authorization/resume. No receipt means wait."""
    events=store.events()
    registrations=[(i,e) for i,e in enumerate(events) if e['kind']=='recovery_review_registered']
    if not registrations:return None
    pos,event=registrations[-1];receipt=event['payload']
    starts=[(i,e) for i,e in enumerate(events) if e['kind']=='recovery_review_started'
            and e['id']==receipt.get('started_event_id')]
    require(len(starts)==1 and starts[0][0]<pos,'recovery_review_order')
    start=starts[0][1]['payload'];raw=receipt['report_text'];record=json.loads(raw)
    require(receipt['authority']=='host_operator_attested_external_task_completion'
            and sha256(raw.encode()).hexdigest()==receipt['report_sha256']
            and start['candidate_sha256']==digest(start['candidate'])==receipt['candidate_sha256']
            and record['task_id']==start['task_id']==receipt['task_id'],'recovery_review_binding')
    validate_report(source,state,start['candidate'],record,events[:pos])
    if record['decision']!='ALLOW_LOCAL_REPAIR':return None
    statuses={}
    priority={'INVESTIGATING':0,'UNVERIFIED':1,'DEFERRED':2,'BLOCKED':3}
    for d in record['dispositions']:
        for key in d['requirement_ids']:
            if key not in statuses or priority[d['status']]>priority[statuses[key]]:statuses[key]=d['status']
    return {'version':VERSION,'registration_event_id':event['id'],
        'candidate_sha256':receipt['candidate_sha256'],'repair_requirement_ids':record['repair_requirement_ids'],
        'requirement_statuses':statuses,'unresolved':start['candidate']['proposal']['parameters']['unresolved']}


def verify_plan(source,state,store):
    recovery=state.get('plan',{}).get('recovery')
    if recovery is None:return
    require(enabled(state) and recovery==registered(source,state,store),'recovery_plan_registration_changed')
