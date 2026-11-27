"""Gate A route in the existing single-agent LangGraph architecture."""
import copy
import json
from hashlib import sha256
from typing import TypedDict
from langgraph.graph import StateGraph,START,END
from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.domain.contracts import Action
from ada.domain.action_audit import LEGACY, policy_from_manifest, audit_metadata, action_json
from ada.domain.readiness import CONDITION_REVIEW_MODES,COUNTEREXAMPLE_REVIEW_MODES,MAX_REQUIREMENTS,DataRequirement,merge_revision,validate_scope,validate_revision_access,validate_revision,validate_analysis
from ada.domain.requirement_trace import analysis_items,resolve_analysis,resolve_pointer_analysis
from ada.domain.requirement_drafting import append_clause_batch,clause_capacity
from ada.domain.requirement_review import review_clause,merge_clause_review,validate_condition_reviews
from ada.policies.readiness import check
from ada.reporting.readiness import report
from ada.adapters.knowledge import KNOWLEDGE_TOOLS,check_requirements
from ada.state import readiness_recovery as recovery
from ada.state import reference_delivery as delivery
from ada.state import relation_reasoning as relations
from ada.state import gate_a_delivery as full_delivery
from ada.domain.reference_policy import (LEGACY as LEGACY_REFERENCE,
    policy_from_manifest as reference_from_manifest)


class GraphState(TypedDict):
    data: dict
    stop: bool


class RunIdentity:
    id='readiness-run'
    version='v1'


def model_failure_category(exc):
    if isinstance(exc,ModelCallError): return exc.category
    from ada.adapters.contract_repair import ContractRepairError
    if isinstance(exc,ContractRepairError): return str(exc)
    safe={'sender_guard_reentrant','stage_sender_active','stage_plan_changed',
          'request_identity_changed','request_reconciled_without_response',
          'request_billing_unknown','run_unregistered','stage_billing_unknown',
          'stage_budget_exhausted','run_budget_exhausted','requirement_budget_exhausted',
          'request_not_pending','invalid_usage'}
    return str(exc) if isinstance(exc,ValueError) and str(exc) in safe else type(exc).__name__


def evidence_aliases(state):
    return {e['id']:f'E{i+1}' for i,e in enumerate(delivery.semantic_evidence(state))}


def resolve_references(action,state):
    # Only exact, allocated aliases are resolved. Unknown ids remain invalid.
    reverse={alias:uid for uid,alias in evidence_aliases(state).items()}
    action.evidence_ids=[reverse.get(ref,ref) for ref in action.evidence_ids]
    if action.tool=='retrieve_evidence' and isinstance(action.parameters.get('evidence_id'),str):
        ref=action.parameters['evidence_id']
        action.parameters['evidence_id']=reverse.get(ref,ref)
    if action.tool=='check_requirement_structure' and isinstance(action.parameters.get('references'),list):
        action.parameters['references']=[reverse.get(ref,ref) if isinstance(ref,str) else ref for ref in action.parameters['references']]
    if isinstance(action.parameters.get('condition_reviews'),list):
        for note in action.parameters['condition_reviews']:
            if isinstance(note,dict) and isinstance(note.get('evidence_ids'),list):
                note['evidence_ids']=[reverse.get(ref,ref) if isinstance(ref,str) else ref for ref in note['evidence_ids']]
    return action


def validate_correction_candidate(value, state, specification, *, source=None):
    """Validate a detached proposal, exposing only safely localized references.

    A diagnostic is never a state transition or acceptance result. No initial
    or corrected proposal is admitted without the original complete validators.
    """
    candidate=copy.deepcopy(state)
    selected=Action.parse(copy.deepcopy(value),audit_policy=policy_from_manifest(candidate.get('manifest',{})))
    action=resolve_references(copy.deepcopy(selected),candidate)
    allowed,reason=check(action,candidate)
    if not allowed:raise ValueError('host_policy_rejected')
    if reference_from_manifest(candidate.get('manifest',{}))!=LEGACY_REFERENCE:
        from ada.adapters.readiness_reference_checks import diagnose_readiness_references
        diagnostic=diagnose_readiness_references(selected,candidate,specification,source=source)
        if diagnostic.errors or diagnostic.skipped_checks:return diagnostic
    if (action.tool in relations.ALL_TOOLS
            and candidate.get('manifest',{}).get('relation_reasoning') in {'relation-reasoning-v2',relations.STAGED}):
        from ada.adapters.relation_reference_checks import diagnose_references
        diagnostic=diagnose_references(action,candidate,specification)
        if diagnostic.errors or diagnostic.skipped_checks:
            return diagnostic
    candidate['tool_calls']+=1
    if action.tool in relations.ALL_TOOLS:
        relations.apply(candidate,action,copy.deepcopy(specification))
    elif action.tool in {'draft_requirements','review_requirements','refine_requirements'}:
        requirement_transition(candidate,action,copy.deepcopy(specification))
    return []


def context(source,state):
    related = relations.context(source,state)
    if related is not None: return related
    state=delivery.projection_state(state)
    # Full evidence and original requirement versions remain in the checkpoint.
    aliases=evidence_aliases(state)
    fields=('id','capability','coverage','specification_refs')
    # Preserve observed source facts beyond the two-item recent window, without
    # prescribing a source order or adding any unobserved source information.
    investigations={'inspect_source','profile_source','test_relationship','read_requirement'}
    latest={}
    for e in state['evidence']:
        if e['tool'] in investigations:
            # Same query against immutable inputs is repeatable; distinct filters,
            # keys and targets must not overwrite one another. Legacy unknown
            # parameters cannot be treated as an unfiltered query.
            key=digest([e['tool'],e['parameters']]) if 'parameters' in e else e['id']
            latest[key]=e
    recent=[e for e in state['evidence'] if e['tool']!='discover_sources'][-2:]
    selected={e['id']:e for e in [*latest.values(),*recent]}
    # Candidate pages are an explicit bounded read window, not accumulated
    # accepted facts. Full events and accepted-version access proofs remain in
    # the checkpoint; an earlier page can be read again with the same tool.
    pages=[e for e in state['evidence'] if e['tool']=='read_requirement'
           and e['observation'].get('rejected_candidate')]
    older_pages={e['id'] for e in pages[:-1]}
    selected={key:value for key,value in selected.items() if key not in older_pages}
    observations=[]
    for e in state['evidence']:
        if e['id'] not in selected: continue
        obs=dict(e['observation'])
        # A shared immutable source version is stated once in context. Keep any
        # different version explicit rather than masking conflicting evidence.
        if obs.get('source_version')==source.version: obs.pop('source_version')
        if e['tool']!='retrieve_evidence' and isinstance(obs.get('rows'),list) and len(obs['rows'])>1:
            obs.update(rows=obs['rows'][:1],projection_omitted_rows=len(obs['rows'])-1,sample_truncated=True)
        observations.append(dict(e,id=aliases[e['id']],observation=obs))
    batching=bool(state['manifest'].get('clause_drafting')) and state['phase']=='requirements'
    completed=state.get('drafted_clause_ids',[])
    current=source.specification['clauses'][len(completed)] if batching and len(completed)<len(source.specification['clauses']) else None
    reviewing=bool(state['manifest'].get('clause_requirement_review')) and state['phase']=='requirement_review'
    reviewed=state.get('reviewed_clause_ids',[])
    review_current=review_clause(source.specification,reviewed) if reviewing else None
    items=state.get('analysis_items',[])
    resolution=state.get('analysis_resolution')
    projection={'scope':'all','omitted_items':0,'full_checkpoint_retained':True}
    if batching:
        items=[x for x in items if x['clause_id']==current['id']];resolution=None
        projection['scope']='current_clause'
    elif reviewing:
        items=[x for x in items if x['clause_id']==review_current['id']]
        keys={x['id'] for x in items}
        if resolution:
            resolution=dict(resolution,projection_only=True,
                resolutions=[x for x in resolution['resolutions'] if x['analysis_id'] in keys],
                exclusions=[x for x in resolution['exclusions'] if x['analysis_id'] in keys])
        projection['scope']='review_clause'
    elif state['phase'] not in {'requirement_analysis','requirement_review'}:
        # Complete definitions/trace remain in the checkpoint. Investigation only
        # needs deep clauses plus non-deep definitions explicitly read at this version.
        read={(e['observation']['requirement']['id'],e['observation']['requirement']['version'])
              for e in state['evidence'] if e['tool']=='read_requirement'}
        clauses={c for r in state['requirements'] if r['coverage']=='deep' or (r['id'],r['version']) in read
                 for c in r['specification_refs']}
        items=[x for x in items if x['clause_id'] in clauses]
        keys={x['id'] for x in items}
        if resolution:
            resolution=dict(resolution,projection_only=True,
                resolutions=[x for x in resolution['resolutions'] if x['analysis_id'] in keys],
                exclusions=[x for x in resolution['exclusions'] if x['analysis_id'] in keys])
        projection.update(scope='deep_or_explicitly_read_clauses',
            omitted_items=len(state.get('analysis_items',[]))-len(items),
            access='read_requirement exposes the full definition and its clause analysis; omitted trace remains checked by the host')
    projection.update(included_items=len(items),omitted_items=len(state.get('analysis_items',[]))-len(items))
    def full_definition(r):
        return r['specification_refs']==[review_current['id']] if reviewing else r['coverage']=='deep' or state['phase'] in {'requirement_analysis','requirement_review'}
    rejected=state.get('rejected_proposal')
    if rejected:
        # Alias nested citations too; checkpoint always retains canonical ids.
        import copy
        rejected=copy.deepcopy(rejected)
        rejected['evidence_ids']=[aliases.get(x,x) for x in rejected['evidence_ids']]
        rejected_notes=rejected.get('parameters',{}).get('condition_reviews')
        for note in rejected_notes if isinstance(rejected_notes,list) else []:
            if isinstance(note,dict) and isinstance(note.get('evidence_ids'),list):
                note['evidence_ids']=[aliases.get(x,x) if isinstance(x,str) else x for x in note['evidence_ids']]
    from ada.adapters.readiness_projection import rejected_candidate_access
    return {'role':'ada','specification':dict(source.specification, **({'method_reference_design_convention':state['method_reference']} if state.get('method_reference') else {})),
            'state':{'phase':state['phase'],
                     **({'gate_a_delivery':full_delivery.VERSION,'historical_relation_lineage':True} if full_delivery.enabled(state) else {}),
                     **({'reference_preparation':state['phase']=='knowledge_preparation',
                         'reference_searches_remaining':max(0,2-delivery.search_attempts(state)) if state['phase']=='knowledge_preparation' else None} if delivery.config(state) else {}),'requirements':[
                {k:v for k,v in r.items() if k!='version'} if full_definition(r)
                else dict({k:r[k] for k in fields},capability=r['capability'].encode()[:128].decode(errors='ignore'))
                for r in state['requirements']],
                     'validation_scope':state['manifest'].get('validation_scope'),
                     'knowledge':state['manifest'].get('knowledge'),
                     'recovery_review':state['manifest'].get('recovery_review'),
                     'knowledge_calls_remaining':state['manifest'].get('knowledge',{}).get('max_calls',0)-state.get('knowledge_calls',0),
                     'requirement_traceability_required':bool(state['manifest'].get('requirement_traceability')),
                     'analysis_reference_mode':state['manifest'].get('analysis_reference_mode','quote'),
                     'rejected_proposal':rejected,
                     'rejected_proposal_access':rejected_candidate_access(state.get('rejected_proposal'),state['requirements']),
                     'rejected_page_projection':({'retained_pages':1,'older_pages':len(older_pages),
                         'access':'Earlier rejected pages remain in the checkpoint; call read_requirement again to read them.'}
                         if older_pages else None),
                     'condition_review_required':bool(state['manifest'].get('clause_requirement_review')),
                     'condition_review_mode':state['manifest'].get('condition_review_mode','legacy'),
                     'review_clause':review_current,'reviewed_clause_ids':reviewed,
                     'clause_drafting':bool(state['manifest'].get('clause_drafting')),
                     'current_clause':current,'drafted_clause_ids':completed,
                     'remaining_requirement_slots':MAX_REQUIREMENTS-len(state['requirements']),
                     'current_clause_requirement_limit':clause_capacity(source.specification,completed,state['requirements']) if batching else None,
                     'analysis_items':items,
                     'analysis_resolution':resolution,'analysis_projection':projection,
                     'requirements_are_summaries':reviewing or state['phase'] not in {'requirement_analysis','requirement_review'},
                     'full_definition_ids':[r['id'] for r in state['requirements'] if full_definition(r)],
                     'deep_definitions_complete':not reviewing,
                     'requirement_revision_mode':'upsert_preserve_omitted',
                     'requirements_review_required':not state.get('requirements_refined',False),
                     'known_evidence':[{'id':aliases[e['id']],'tool':e['tool'],
                        **({'source':e['observation']['source']} if e['observation'].get('source') is not None else {}),
                        **({'parameters':e['parameters']} if e.get('parameters') is not None else {})}
                        for e in state['evidence']],
                     'observation_source_version':source.version,
                     'plan_id':state.get('plan',{}).get('id'),'last_error':state.get('last_error'),
                     'calls_remaining':state['manifest'].get('plan',{}).get('max_proposals_per_run',22)-state['model_calls'],'scope':'data readiness only',
                     'discovery':{'sources':source.catalog,'rules':source.rules,'acceptance_catalog':source.conditions} if state['discovered'] else None},
            'observations':observations, 'documents':{}}


def requirement_transition(d, action, specification):
    """The authoritative requirement transition, without tools or persistent I/O.

    Execution uses this same function; admission uses a detached state copy. It
    returns proposed audit events for the executor to persist after admission.
    """
    p,tool=action.parameters,action.tool
    events=[]
    values=p['requirements']
    if not isinstance(values,list) or not 1<=len(values)<=MAX_REQUIREMENTS: raise ValueError('requirement_count')
    refs={c['id'] for c in specification['clauses']}
    reqs=[DataRequirement.parse(x,refs).record() for x in values]
    batching=tool=='draft_requirements' and d['manifest'].get('clause_drafting')
    reviewing=tool=='review_requirements' and d['manifest'].get('clause_requirement_review')
    updates=reqs
    reviewed=d.get('reviewed_clause_ids',[])
    if reviewing:
        reqs,reviewed=merge_clause_review(specification,reviewed,d['requirements'],updates)
    condition_review=None
    if d['manifest'].get('clause_requirement_review') and tool in {'review_requirements','refine_requirements'}:
        condition_review=validate_condition_reviews(p['condition_reviews'],d['requirements'],updates,d['evidence'],action.evidence_ids,investigated=tool=='refine_requirements',review_mode=d['manifest'].get('condition_review_mode','legacy'))
    completed=d.get('drafted_clause_ids',[]); complete=True
    if batching:
        reqs,completed,complete=append_clause_batch(specification,d['manifest'].get('validation_scope'),completed,d['requirements'],reqs)
    if not batching or complete: validate_scope(reqs,d['manifest'].get('validation_scope'))
    if tool=='refine_requirements':
        validate_revision_access(d['requirements'],reqs,d['evidence'],action.evidence_ids)
        reqs=merge_revision(d['requirements'],reqs)
    if tool=='review_requirements': validate_revision(d['requirements'],reqs)
    ids={r['id'] for r in reqs}
    if len(ids)!=len(reqs) or any(not set(r['dependencies'])<=ids or r['id'] in r['dependencies'] for r in reqs): raise ValueError('requirement_dependencies')
    if not batching or complete:
        if set(x for r in reqs for x in r['specification_refs'])!=refs: raise ValueError('specification_coverage_missing')
        if not any(r['coverage']=='deep' for r in reqs): raise ValueError('deep_scope_missing')
    if full_delivery.enabled(d) and tool=='refine_requirements':
        if p['resolutions'] or p['exclusions']:
            raise ValueError('delivery_no_fabricated_analysis_trace')
    elif (batching or tool in {'review_requirements','refine_requirements'}) and d['manifest'].get('requirement_traceability'):
        items=d['analysis_items']
        if batching:
            current_ids={x['id'] for x in items if x['clause_id']==completed[-1]}
            if any(x.get('analysis_id') not in current_ids for x in p['resolutions']+p['exclusions']):
                raise ValueError('clause_batch_trace_outside_clause')
            items=[x for x in items if x['clause_id'] in completed]
        if reviewing:
            current_ids={x['id'] for x in items if x['clause_id']==reviewed[-1]}
            if any(x.get('analysis_id') not in current_ids for x in p['resolutions']+p['exclusions']):
                raise ValueError('clause_review_trace_outside_clause')
        resolver=resolve_pointer_analysis if d['manifest'].get('analysis_reference_mode') in {'field_pointer_v1','field_pointer_v2'} else resolve_analysis
        resolution=resolver(items,reqs,specification,
            p['resolutions'],p['exclusions'],d.get('analysis_resolution') if batching or reviewing or tool=='refine_requirements' else None,
            **({'reference_mode':d['manifest']['analysis_reference_mode']} if resolver is resolve_pointer_analysis else {}))
        d['analysis_resolution']=resolution
        events.append(('analysis_resolution',resolution))
    if tool in {'review_requirements','refine_requirements'}:
        events.append(('requirements_revised',{'previous_versions':{r['id']:r['version'] for r in d['requirements']},'new_versions':{r['id']:r['version'] for r in reqs}}))
        if tool=='refine_requirements': d['requirements_refined']=True
        else: d['requirement_draft_reviewed']=not reviewing or len(reviewed)==len(specification['clauses'])
    d['requirements']=reqs
    d['phase']=('requirement_analysis' if d['manifest'].get('requirement_analysis') else 'requirement_review' if d['manifest'].get('requirement_draft_review') else 'discovery') if tool=='draft_requirements' else 'discovery' if tool=='review_requirements' else 'investigation'
    if batching:
        d['drafted_clause_ids']=completed
        d['phase']=('requirement_review' if d['manifest'].get('clause_requirement_review') else 'discovery') if complete else 'requirements'
    if reviewing:
        d['reviewed_clause_ids']=reviewed
        d['phase']=('investigation' if d['discovered'] else 'discovery') if len(reviewed)==len(specification['clauses']) else 'requirement_review'
    if condition_review:
        d.setdefault('condition_reviews',[]).append(condition_review)
        events.append(('condition_review',condition_review))
    for r in reqs: events.append(('requirement',r))
    observation={'requirements_version':digest(reqs),'count':len(reqs),'coverage':'clause references checked; semantic coverage needs independent evaluation',
                 'drafted_clause_ids':completed if batching else None,'draft_complete':complete}
    return observation,events


def validate_candidate_seed(seed,manifest,source):
    """Check the immutable import payload; the CLI verifies its parent/ledger provenance."""
    fields={'lineage','requirements','analysis_items','analysis_resolution','queries'}
    if not isinstance(seed,dict) or set(seed)!=fields:
        raise ValueError('candidate_seed_contract')
    lineage=seed['lineage']
    if (not isinstance(lineage,dict) or lineage!=manifest.get('candidate_lineage') or
        lineage.get('source_version')!=source.version or
        lineage.get('candidate_snapshot_sha256')!=digest({k:seed[k] for k in fields-{'lineage'}})):
        raise ValueError('candidate_seed_changed')
    if not manifest.get('clause_requirement_review'):
        raise ValueError('candidate_seed_requires_clause_review')
    trace=seed['analysis_resolution']
    if (not isinstance(trace,dict) or
            trace.get('reference_mode','quote')!=manifest.get('analysis_reference_mode','quote')):
        raise ValueError('candidate_seed_reference_mode_changed')
    refs={c['id'] for c in source.specification['clauses']}
    requirements=seed['requirements']
    if not isinstance(requirements,list) or not 1<=len(requirements)<=MAX_REQUIREMENTS:
        raise ValueError('candidate_seed_requirements')
    parsed=[DataRequirement.parse({k:v for k,v in r.items() if k!='version'},refs).record() for r in requirements]
    if digest(parsed)!=digest(requirements): raise ValueError('candidate_seed_requirement_version')
    validate_scope(parsed,manifest.get('validation_scope'))
    if {c for r in parsed for c in r['specification_refs']}!=refs:
        raise ValueError('candidate_seed_clause_coverage')
    if not isinstance(seed['queries'],list) or any(q.get('tool') not in {
            'discover_sources','inspect_source','profile_source','test_relationship'} for q in seed['queries']):
        raise ValueError('candidate_seed_query_contract')
    if manifest.get('candidate_revalidate_before_review') and not seed['queries']:
        raise ValueError('candidate_revalidation_queries_required')


def run(source,model,tools,store,manifest,*,offline_owner=False,pause_after=None,candidate_seed=None,acceptance_review=None):
    audit_policy=policy_from_manifest(manifest)
    reference_policy=reference_from_manifest(manifest)
    if getattr(model,'reference_policy',LEGACY_REFERENCE)!=reference_policy:
        raise ValueError('reference_run_policy_mismatch')
    if not offline_owner and getattr(tools,'owner_model',None) is not None:
        if getattr(tools.owner_model,'reference_policy',LEGACY_REFERENCE)!=reference_policy:
            raise ValueError('reference_owner_policy_mismatch')
    from ada.domain.mapping_representation import STRICT, policy_from_manifest as mapping_from_manifest
    mapping_policy = mapping_from_manifest(manifest)
    if getattr(model, 'mapping_policy', STRICT) != mapping_policy:
        raise ValueError('mapping_run_policy_mismatch')
    if not offline_owner and getattr(tools, 'owner_model', None) is not None:
        if getattr(tools.owner_model, 'mapping_policy', STRICT) != mapping_policy:
            raise ValueError('mapping_owner_policy_mismatch')
    if getattr(model,'audit_policy',LEGACY)!=audit_policy:
        raise ValueError('action_audit_run_policy_mismatch')
    if not offline_owner and getattr(tools,'owner_model',None) is not None:
        if getattr(tools.owner_model,'audit_policy',LEGACY)!=audit_policy:
            raise ValueError('action_audit_owner_policy_mismatch')
    if manifest.get('recovery_review') is not None and (
            manifest['recovery_review']!=recovery.VERSION or not manifest.get('independent_acceptance_required')):
        raise ValueError('recovery_requires_independent_acceptance')
    knowledge=getattr(tools,'knowledge',None)
    original_request_reader=getattr(model,'original_request_reader',None)
    correction=manifest.get('contract_repair')
    if correction is not None:
        if correction!='contract-repair-v1' or not callable(getattr(model,'propose_checked',None)):
            raise ValueError('contract_repair_configuration')
        model.bind_repair_store(store)
    knowledge_config=manifest.get('knowledge')
    if knowledge_config is not None:
        if (not isinstance(knowledge_config,dict) or set(knowledge_config)!={'session','max_calls'}
                or type(knowledge_config['max_calls']) is not int or not 1<=knowledge_config['max_calls']<=16
                or knowledge is None or knowledge_config['session']!=knowledge.identity):
            raise ValueError('knowledge_configuration_mismatch')
        knowledge.check_current()
        # A single adapter instance protects projection, reserved sends and retries.
        adapter=getattr(model,'model',model)
        from ada.adapters.readiness_model import ReadinessModel
        if isinstance(adapter,ReadinessModel): adapter.bind_knowledge(knowledge)
    elif knowledge is not None:
        raise ValueError('knowledge_manifest_required')
    delivery.validate(manifest,knowledge)
    relations.validate(manifest)
    full_delivery.validate(manifest,source)
    if manifest.get('clause_requirement_review') and not manifest.get('clause_drafting'):
        raise ValueError('clause_review_requires_clause_drafting')
    if manifest.get('clause_drafting') and not (manifest.get('requirement_analysis') and manifest.get('requirement_traceability')):
        raise ValueError('clause_drafting_requires_analysis_and_traceability')
    if manifest.get('analysis_reference_mode','quote') not in {'quote','field_pointer_v1','field_pointer_v2'}:
        raise ValueError('unsupported_analysis_reference_mode')
    if manifest.get('analysis_reference_mode') in {'field_pointer_v1','field_pointer_v2'} and not manifest.get('requirement_traceability'):
        raise ValueError('analysis_pointers_require_traceability')
    if manifest.get('condition_review_mode','legacy') not in CONDITION_REVIEW_MODES:
        raise ValueError('unsupported_condition_review_mode')
    if manifest.get('condition_review_mode') in COUNTEREXAMPLE_REVIEW_MODES and not manifest.get('clause_requirement_review'):
        raise ValueError('counterexample_requires_clause_review')
    identity=RunIdentity()

    def accept_current(d,view_path=None):
        recovery.verify_plan(source,d,store)
        if d['manifest'].get('independent_acceptance_required'):
            if not d.get('acceptance_plan'):
                raise ValueError('independent_acceptance_plan_required')
            frozen=d['acceptance_plan']
            from ada.state.readiness_review import verify_review_registration,preparation_actions
            verify_review_registration(source,d,store.events())
            # The model has no tool that writes this host-side event. Check its
            # exact content on every use, including restart and artifact replay.
            events=store.events()
            freezes=[i for i,e in enumerate(events) if e['kind']=='acceptance_plan_frozen'
                     and digest(e['payload'])==digest(frozen)]
            if not freezes:
                raise ValueError('acceptance_plan_registration_missing')
            # PASS versus FIXED depends on this baseline. Recompute it from the
            # immutable sources and check the actual post-freeze event, not only
            # matching version labels in a mutable checkpoint.
            before=tools.accept(acceptance_plan=frozen,requirements=d['requirements'],execution_plan=d['plan'])
            baselines=[(i,e) for i,e in enumerate(events) if e['kind']=='before_acceptance']
            if (not baselines or digest(d.get('before'))!=digest(before) or
                    digest(baselines[-1][1]['payload'])!=digest(before) or
                    baselines[-1][0]<=min(freezes)):
                raise ValueError('acceptance_baseline_changed')
            preparation_ids={e['id'] for e in preparation_actions(events)}
            preparations=[i for i,e in enumerate(events) if e['id'] in preparation_ids]
            if preparations and baselines[-1][0]>=min(preparations):
                raise ValueError('acceptance_baseline_order')
            return tools.accept(view_path,acceptance_plan=frozen,
                requirements=d['requirements'],execution_plan=d['plan'])
        return tools.accept(view_path)

    state=store.load()
    if state:
        if state['manifest']!=manifest or state['source_version']!=source.version:
            raise ValueError('resume_version_changed')
        if manifest.get('candidate_lineage'):
            validate_candidate_seed(state.get('candidate_seed'),manifest,source)
            if candidate_seed is not None and digest(candidate_seed)!=digest(state['candidate_seed']):
                raise ValueError('candidate_seed_changed')
        elif candidate_seed is not None:
            raise ValueError('candidate_seed_resume_missing_lineage')
        source.check_unchanged()
        delivery.verify(state,knowledge)
        full_delivery.verify(source,state,store,knowledge,original_request_reader)
        if (manifest.get('relation_reasoning')==relations.STAGED
                and not full_delivery.enabled(state) and state.get('phase')=='relation_mapping'):
            # A checkpoint is an external boundary. In-memory transitions and
            # projections use the validated staged object without revalidation.
            from ada.domain.relation_staging import verify_stage
            verify_stage(state,source.specification)
        recovery.verify_plan(source,state,store)
        if state.get('pending_effect'):
            state['stop_reason']='SYSTEM_BLOCKED_UNKNOWN_EFFECT'; store.save(state)
            return report(state,store.run_id)
        pending_report=(state['manifest'].get('execute_approved_plan') and state.get('phase')=='reporting'
            and state.get('acceptance') and state.get('stop_reason') in {
                'DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING','ACCEPTANCE_NOT_SATISFIED','REQUIREMENT_ACCEPTANCE_COMPLETE',
                'PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED'})
        if state.get('done') or pending_report:
            # A historic PASS is not evidence that today's artifact still exists.
            if state.get('acceptance'):
                previous=state['acceptance']
                try:
                    current=accept_current(state,state.get('artifact',{}).get('view_path'))
                    valid=current==previous
                except (ValueError,OSError,KeyError,TypeError):
                    current=None; valid=False
                if not valid:
                    state['acceptance']=current
                    state['acceptance_invalidated']=True
                    state['stop_reason']='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
                    state['done']=True  # Persist terminality with invalidation, even if reporting is interrupted again.
                    store.append(identity,'acceptance_invalidated',{'previous':previous,'current':current})
                    store.save(state)
            result=report(state,store.run_id)
            if pending_report and not state.get('done'):
                state['done']=True;store.save(state);store.append(identity,'report',result)
            return result
    else:
        if candidate_seed is not None or manifest.get('candidate_lineage'):
            validate_candidate_seed(candidate_seed,manifest,source)
        state={'manifest':manifest,'source_version':source.version,'phase':'requirement_analysis' if manifest.get('clause_drafting') else 'requirements','requirements':[],
               'evidence':[],'model_calls':0,'tool_calls':0,'discovered':False,'gate_denials':0,
               'alignments':0,'pending_effect':False,'done':False}
        delivery.initialize(state,knowledge)
        relations.initialize(state)
        store.append(identity,'use_case',source.specification)
        store.append(identity,'manifest',manifest)
        if candidate_seed is not None:
            seed=copy.deepcopy(candidate_seed)
            state.update(candidate_seed=seed,requirements=copy.deepcopy(seed['requirements']),
                analysis_items=copy.deepcopy(seed['analysis_items']),analysis_resolution=copy.deepcopy(seed['analysis_resolution']),
                requirement_analysis_done=True,drafted_clause_ids=[c['id'] for c in source.specification['clauses']],
                reviewed_clause_ids=[],requirements_refined=False,requirement_draft_reviewed=False,
                phase='discovery' if manifest.get('candidate_revalidate_before_review') else 'requirement_review',candidate_query_cursor=0)
            observation={'lineage':seed['lineage'],'requirements_version':digest(seed['requirements']),
                'analysis_version':digest(seed['analysis_items']),'model_candidate_import':True,'formal_acceptance':False}
            event_id=store.append(identity,'candidate_import',observation)
            state['evidence'].append({'id':event_id,'tool':'candidate_import','observation':observation})
            store.append(identity,'analysis_resolution',seed['analysis_resolution'])
            for r in seed['requirements']:
                store.append(DataRequirement(r['id'],r['version'],r),'requirement',r)
        store.save(state)

    def sync_repair_metadata(d):
        # The coordinator commits its one-shot claim before transport in the
        # same store. Never overwrite it with the graph's older business copy.
        if correction:
            from ada.adapters.contract_repair import CLAIM_KEY
            from ada.state.contract_repair_session import SESSION_KEY,OUTCOME_KEY
            current=store.load()
            for key in (CLAIM_KEY,SESSION_KEY,OUTCOME_KEY):
                if key in current:d[key]=copy.deepcopy(current[key])

    def propose(s):
        d=s['data']; source.check_unchanged()
        delivery.verify(d,knowledge)
        if d.get('action'): return {'data':d,'stop':False}
        if (d['model_calls']>=d['manifest'].get('plan',{}).get('max_proposals_per_run',22)
                or delivery.derivation_budget_exhausted(d)):
            d['stop_reason']='INCOMPLETE_CALL_LIMIT'; return {'data':d,'stop':True}
        try:
            if knowledge is not None:
                knowledge.check_current()
                for entry in d['evidence']:
                    if entry['tool'] in KNOWLEDGE_TOOLS or entry['observation'].get('knowledge_session'):
                        knowledge.validate_observation(entry['observation'])
            req=d['requirements'][0]['id'] if d['requirements'] else 'requirements'
            request_id=f'{store.run_id}:ada:{d["model_calls"]}'
            envelope=context(source,d)
            if correction:
                def live(envelope):
                    source.check_unchanged()
                    if knowledge is not None:knowledge.check_current()
                    delivery.verify(d,knowledge)
                def pure_host(value):
                    return validate_correction_candidate(value,d,source.specification,source=source)
                try:
                    raw,usage=model.propose_checked(envelope,request_id,req,host_validate=pure_host,
                        live_check=live,repair_tools=set(relations.ALL_TOOLS)|{
                            'draft_requirements','review_requirements','refine_requirements'})
                finally:sync_repair_metadata(d)
            else:raw,usage=model.propose(envelope,request_id,req)
            request_id=usage.get('request_id',request_id)
            response_event=None
            if (full_delivery.enabled(d) or d['manifest'].get('relation_reasoning')==relations.STAGED
                    or (d['manifest'].get('plan',{}).get('version')==
                    'gate-a-stage-plan-v30-priority-delivery' and
                    d['manifest'].get('budget_window')=='priority-qualification')):
                if not callable(original_request_reader):
                    raise ValueError('delivery_original_request_reader_required')
                original=original_request_reader(request_id,envelope)
                # Handoff evidence is reconstructed from the settled ledger;
                # transient provider-envelope hashes are not ledger receipts.
                settled_usage=full_delivery.canonical_settled_usage(original)
                usage_event=store.append(identity,'model_usage',settled_usage)
                raw_sha=sha256(raw.encode()).hexdigest()
                response_event=store.append(identity,'model_response',{'request_id':request_id,
                    'raw_wire_sha256':settled_usage['raw_wire_sha256'],
                    'host_action_sha256':raw_sha,'thin_binding':usage.get('thin_binding'),
                    'raw_is_host_interpretation':bool(usage.get('thin_binding')) or mapping_policy!=STRICT,
                    'projection_sha256':original['projection'],'envelope':envelope,
                    'usage_event_id':usage_event,**full_delivery.mapping_usage_metadata(original),
                    **full_delivery.reference_usage_metadata(original),
                    **(audit_metadata(action_json(raw,audit_policy),audit_policy)
                                                  if audit_policy!=LEGACY else {})})
            else:store.append(identity,'model_usage',usage)
            # Settled request can be replayed after interruption before this checkpoint.
            action=resolve_references(Action.parse(action_json(raw,audit_policy),audit_policy=audit_policy),d)
            d['model_calls']+=1
            d['action']=vars(action)
            d['action_origin']='model'
            binding={}
            if response_event:
                binding_id=store.append(identity,'model_action_bound',{'response_event_id':response_event,
                    'request_id':request_id,'action_sha256':digest(vars(action))})
                binding={'response_binding_event_id':binding_id}
            d['action_id']=store.append(identity,'action',dict(vars(action),call=d['model_calls'],origin='model',**binding))
            store.save(d)
            return {'data':d,'stop':False}
        except Exception as exc:
            d['stop_reason']='INCOMPLETE_MODEL_'+model_failure_category(exc)
            status=getattr(exc,'http_status',None)
            details={'category':d['stop_reason']}
            if type(status) is int and 100<=status<=599: details['http_status']=status
            store.append(identity,'model_error',details)
            return {'data':d,'stop':True}

    def delivery_review(s):
        d=s['data']
        completed=full_delivery.advance(source,d,store,knowledge,original_request_reader)
        return {'data':d,'stop':not completed}

    def needs_recovery(d):
        return recovery.enabled(d) and d.get('recovery_request') and not d.get('plan')

    def recover_plan(s):
        d=s['data']
        receipt=recovery.registered(source,d,store)
        if receipt is None:
            d['stop_reason']=recovery.WAITING;store.save(d)
            return {'data':d,'stop':True}
        proposal=d['recovery_request']
        action=Action('align_plan',copy.deepcopy(proposal['parameters']),proposal['reason'],proposal['evidence_ids'])
        d['action']=vars(action);d['action_origin']='harness_recovery'
        d['action_id']=store.append(identity,'action',dict(vars(action),call=None,origin='harness_recovery'))
        d.pop('stop_reason',None);store.save(d)
        return {'data':d,'stop':False}

    def needs_validation(d):
        return bool(d.get('artifact')) and not d.get('acceptance') and not d.get('pending_effect')

    def needs_independent_review(d):
        return (d['manifest'].get('independent_acceptance_required') and
                d.get('plan') and d.get('approval') and not d.get('acceptance_plan')
                and not d.get('artifact') and not d.get('pending_effect'))

    def independent_review(s):
        d=s['data']
        frozen=acceptance_review(source,d,store) if acceptance_review else None
        if frozen is None:
            d['stop_reason']='WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
            store.append(identity,'acceptance_review_requested',{
                'requirements_sha256':digest(d['requirements']),
                'execution_plan_id':d['plan']['id'],'source_version':source.version})
            store.save(d)
            return {'data':d,'stop':True}
        # Verify content and actual before-state before recording the plan or
        # allowing preparation. Callback is host-injected, not a model action.
        before=tools.accept(acceptance_plan=frozen,requirements=d['requirements'],execution_plan=d['plan'])
        d['acceptance_plan']=frozen
        store.append(identity,'acceptance_plan_frozen',frozen)
        d['before']=before
        store.append(identity,'before_acceptance',before)
        d.pop('stop_reason',None)
        store.save(d)
        return {'data':d,'stop':False}

    def needs_preparation(d):
        return (d['manifest'].get('execute_approved_plan') and d.get('plan') and d.get('approval')
                and not d.get('artifact') and not d.get('pending_effect'))

    def prepare_approved(s):
        d=s['data']
        if not d.get('action'):
            refs=[e['id'] for e in d['evidence'] if e['tool']=='align_plan']
            action=Action('prepare_view',{'plan_id':d['plan']['id']},'Execute the approved version-bound sandbox plan',refs)
            d['action']=vars(action);d['action_origin']='harness'
            d['action_id']=store.append(identity,'action',dict(vars(action),call=None,origin='harness'))
            store.save(d)
        return {'data':d,'stop':False}

    def needs_revalidation(d):
        return (d.get('candidate_seed') is not None and d['phase'] in {'discovery','investigation'}
                and d['candidate_query_cursor']<len(d['candidate_seed']['queries']))

    def revalidate_query(s):
        # Replay only parent model-selected read-only queries, through today's
        # normal gate/executor. Parent observations are never imported as facts.
        d=s['data']
        if not d.get('action'):
            query=d['candidate_seed']['queries'][d['candidate_query_cursor']]
            refs=[e['id'] for e in d['evidence']][-1:]
            action=Action(query['tool'],copy.deepcopy(query['parameters']),
                'Revalidate a recorded parent model query against the unchanged authorized source',refs)
            d['action']=vars(action);d['action_origin']='parent_query_revalidation'
            d['action_id']=store.append(identity,'action',dict(vars(action),call=None,origin=d['action_origin']))
            store.save(d)
        return {'data':d,'stop':False}

    def next_work(d):
        return ('delivery_review' if full_delivery.enabled(d) and d['phase']==full_delivery.PHASE else 'recovery' if needs_recovery(d) else 'review' if needs_independent_review(d) else 'validate' if needs_validation(d) else 'prepare' if needs_preparation(d)
                else 'revalidate' if needs_revalidation(d) else 'propose')

    def validate_artifact(s):
        # Completion of a prepared view must not depend on the model asking for
        # validation. Use the same gate/executor/evidence path, without an LLM call.
        d=s['data']
        if not d.get('action'):
            refs=[e['id'] for e in d['evidence'] if e['tool']=='prepare_view']
            action=Action('accept_requirements',{},'Mandatory external check of the prepared artifact',refs)
            d['action']=vars(action); d['action_origin']='harness'
            d['action_id']=store.append(identity,'action',dict(vars(action),call=None,origin='harness'))
            store.save(d)
        return {'data':d,'stop':False}

    def gate(s):
        d=s['data']; action=Action.parse(d['action'],audit_policy=audit_policy)
        allowed,reason=check(action,d)
        d['gate_id']=store.append(identity,'gate',{'action_id':d['action_id'],'allowed':allowed,'reason':reason})
        if not allowed:
            d['gate_denials']+=1; d['last_error']=reason; d['rejected_proposal']=d.pop('action')
            if d['gate_denials']>=2 or d.get('action_origin')=='parent_query_revalidation':
                d['stop_reason']='INCOMPLETE_GATE_'+reason
            store.save(d)
        return {'data':d,'stop':not allowed and (d['gate_denials']>=2 or d.get('action_origin')=='parent_query_revalidation')}

    def execute(s):
        d=s['data']
        if not d.get('action'): return {'data':d,'stop':False}
        action=Action.parse(d['action'],audit_policy=audit_policy); p=action.parameters; tool=action.tool
        stop=False; owner_requested=False
        previous_requirements_sha256=digest(d['requirements'])
        previous_alignments=d['alignments']
        d['tool_calls']+=1
        try:
            source.check_unchanged()
            if knowledge is not None: knowledge.check_current()
            if tool in relations.ALL_TOOLS:
                observation=relations.apply(d,action,source.specification)
                if d.get("done"): stop=True
            elif tool in KNOWLEDGE_TOOLS:
                d['knowledge_calls']=d.get('knowledge_calls',0)+1
                if tool=='search_knowledge':
                    if delivery.config(d):
                        d['reference_search_attempts']=delivery.search_attempts(d)+1
                    observation=knowledge.search(p['query'],p['offset'],audience='cloud')
                elif tool=='read_knowledge':
                    observation=knowledge.read(p['document_id'],p['section_id'],p['document_sha256'],p['offset'],audience='cloud')
                elif tool=='read_knowledge_document':
                    d['reference_read_attempts']=d.get('reference_read_attempts',0)+1
                    observation=knowledge.read_document(p['document_id'],p['document_sha256'],audience='cloud')
                else:
                    observation=check_requirements(p['requirements'],[c['id'] for c in source.specification['clauses']],
                        p['references'],d['evidence'],knowledge,current_requirements=d['requirements'],
                        mode='append' if d['phase']=='requirements' and d['manifest'].get('clause_drafting') else 'upsert')
            elif tool in {'draft_requirements','review_requirements','refine_requirements'}:
                observation,events=requirement_transition(d,action,source.specification)
                for kind,payload in events:
                    subject=DataRequirement(payload['id'],payload['version'],payload) if kind=='requirement' else identity
                    store.append(subject,kind,payload)
            elif tool=='analyze_requirements':
                validate_analysis(p['analyses'],{c['id'] for c in source.specification['clauses']})
                observation={'analyses':p['analyses'],'model_candidate_analysis':True,'formal_acceptance':False}
                d['analysis_items']=analysis_items(p['analyses'])
                d['requirement_analysis_done']=True;d['phase']='requirements' if d['manifest'].get('clause_drafting') else 'requirement_review'
            elif tool=='discover_sources':
                observation=source.discover(); d['discovered']=True; d['phase']='investigation'
            elif tool in {'inspect_source','profile_source','test_relationship'}:
                if reference_policy!=LEGACY_REFERENCE:
                    from ada.adapters.source_reference_checks import check_source_parameters
                    check_source_parameters(source,tool,p)
                if tool=='inspect_source': observation=source.inspect(p['source'],p['where'])
                elif tool=='profile_source': observation=source.profile(p['source'],p['keys'])
                else: observation=source.relationship(p['source'],p['target'],p['keys'],p['target_keys'])
            elif tool=='read_requirement':
                matches=[r for r in d['requirements'] if r['id']==p['requirement_id']]
                if len(matches)!=1: raise ValueError('requirement_missing')
                observation={'requirement':matches[0],'read_only':True}
                from ada.adapters.readiness_projection import rejected_candidate_page
                page=rejected_candidate_page(d.get('rejected_proposal'),d['requirements'],p['requirement_id'])
                if page is not None:
                    observation['rejected_candidate']=page
            elif tool=='retrieve_evidence':
                found=[e for e in d['evidence'] if e['id']==p['evidence_id']]
                if len(found)!=1: raise ValueError('evidence_missing')
                observation=found[0]['observation']
            elif tool=='clarify_rules':
                if d['alignments']>=d['manifest'].get('plan',{}).get('max_owner_calls_per_run',2):
                    raise ValueError('alignment_limit')
                owner_requested=True
                observation=tools.clarify(p['questions'],f'{store.run_id}:owner:{d["alignments"]}',offline_owner)
                d['alignments']+=1
            elif tool=='align_plan':
                if d.get('recovery_request') and p!=d['recovery_request']['parameters']:
                    raise ValueError('recovery_plan_proposal_changed')
                limit=d['manifest'].get('plan',{}).get('max_owner_calls_per_run',2) if recovery.enabled(d) else 2
                if d['alignments']>=limit: raise ValueError('alignment_limit')
                pending=bool(p['unresolved']) and recovery.enabled(d)
                if pending and not d.get('recovery_request'):
                    # Keep the exact model proposal; neither owner nor sandbox is
                    # called until an external review is registered by the host.
                    d['recovery_request']=copy.deepcopy(d['action'])
                    d['phase']='resolution';d['stop_reason']=recovery.WAITING;stop=True
                    observation={'independent_recovery_review_required':True,
                                 'uncertainties':p['unresolved'],'status':'INVESTIGATING','approval':False}
                else:
                    kwargs={'recovery_state':d,'recovery_store':store} if pending else {}
                    plan=tools.plan(p,d['requirements'],d['evidence'],**kwargs)
                    d['phase']='resolution'
                    owner_requested=True
                    observation,approval=tools.align(p,plan,f'{store.run_id}:owner:{d["alignments"]}',offline_owner)
                    d['alignments']+=1; d['plan']=plan; d['approval']=approval
                    d['before']=tools.accept()
                    store.append(identity,'before_acceptance',d['before'])
                    store.append(identity,'plan',plan); store.append(identity,'approval',approval)
                    d['phase']='ready_for_sandbox' if approval else 'resolution'
                    observation=dict(observation,plan_id=plan['id'],approved=bool(approval),before=d['before'])
            elif tool=='prepare_view':
                recovery.verify_plan(source,d,store)
                if d['manifest'].get('independent_acceptance_required'):
                    accept_current(d)  # Reject stale review before any side effect.
                previous=d.pop('acceptance',None)
                if previous is not None:
                    store.append(identity,'acceptance_invalidated',{
                        'previous':previous,'reason':'new_artifact_requires_acceptance'})
                d['pending_effect']=True; store.save(d)
                observation=tools.prepare(d['plan'],d['approval'],store.directory)
                d['artifact']=observation; d['pending_effect']=False; d['phase']='validating'
            elif tool=='accept_requirements':
                observation=accept_current(d,d.get('artifact',{}).get('view_path'))
                d['acceptance']=observation; d['phase']='reporting'
                store.append(identity,'acceptance',observation)
                if d['manifest'].get('execute_approved_plan') and d.get('action_origin')=='harness':
                    d['stop_reason']=('REQUIREMENT_ACCEPTANCE_COMPLETE' if observation.get('formal_outcome')=='PASS'
                        else 'PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED' if d['plan'].get('recovery') and observation['passed'] else 'DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING' if observation['passed'] else 'ACCEPTANCE_NOT_SATISFIED')
                    stop=True
            elif tool=='finish':
                observation={'model_explanation':p['reason'],'formal_result':'external acceptance only'}
                d['stop_reason']=('REQUIREMENT_ACCEPTANCE_COMPLETE' if d.get('acceptance',{}).get('formal_outcome')=='PASS'
                    else 'DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING' if d.get('acceptance',{}).get('passed') else 'INCOMPLETE_OR_UNRESOLVED')
                stop=True
            else: raise ValueError('tool_not_implemented')
            revalidating=d.get('action_origin')=='parent_query_revalidation'
            if revalidating:
                query=d['candidate_seed']['queries'][d['candidate_query_cursor']]
                if (tool!=query['tool'] or digest(p)!=digest(query['parameters']) or
                        digest(observation)!=query['observation_sha256']):
                    raise ValueError('candidate_source_observation_changed')
            if not (tool=='read_requirement' and observation.get('rejected_candidate')):
                d['last_error']=None;d.pop('rejected_proposal',None)
            result=store.append(identity,'execution',{'action_id':d['action_id'],'gate_id':d['gate_id'],'success':True,'tool':tool})
            entry={'tool':tool,'observation':observation}
            if tool in {'inspect_source','profile_source','test_relationship','read_requirement','search_knowledge','read_knowledge','read_knowledge_document'}: entry['parameters']=p
            if tool=='read_knowledge_document': entry['reference_search_evidence_ids']=action.evidence_ids
            evidence_id=store.append(identity,'evidence',dict(entry,execution_id=result,source_version=source.version))
            d['evidence'].append(dict(entry,id=evidence_id))
            delivery.completed(d,tool,observation)
            if d.get('done'): stop=True
            if revalidating:
                store.append(identity,'source_revalidation',dict(query,query_index=d['candidate_query_cursor'],
                    parent_run_id=d['candidate_seed']['lineage']['parent_run_id'],
                    child_action_id=d['action_id'],child_gate_id=d['gate_id'],child_execution_id=result,
                    child_evidence_id=evidence_id,formal_acceptance=False))
                d['candidate_query_cursor']+=1
                if (d['manifest'].get('candidate_revalidate_before_review') and
                        d['candidate_query_cursor']==len(d['candidate_seed']['queries']) and
                        not d.get('requirement_draft_reviewed')):
                    d['phase']='requirement_review'
        except Exception as exc:
            from ada.adapters.source_reference_checks import SourceReferenceError,SourceAccessReferenceError
            reference_errors=(copy.deepcopy(exc.reference_errors)
                if reference_policy!=LEGACY_REFERENCE and isinstance(exc,(SourceReferenceError,SourceAccessReferenceError)) else None)
            reason=exc.category if isinstance(exc,ModelCallError) else str(exc) if isinstance(exc,(ValueError,PermissionError)) else type(exc).__name__
            # Tools use categorical errors only; never persist transport exception text.
            category='ACCESS_BLOCKED' if isinstance(exc,PermissionError) else 'TOOL_CONTRACT_OR_SYSTEM'
            store.append(identity,'execution',{'action_id':d['action_id'],'gate_id':d['gate_id'],'tool':tool,'success':False,'category':category,'reason':reason[:120],
                'owner_calls_completed':d['alignments']-previous_alignments,'phase_after':d['phase'],
                **({'reference_errors':reference_errors} if reference_errors is not None else {})})
            d['last_error']={'category':category,'tool':tool,'reason':reason[:120]}
            if reference_errors is not None:d['last_error']['reference_errors']=reference_errors
            d['rejected_proposal']=d['action']
            d['contract_errors']=d.get('contract_errors',0)+1
            if (d['pending_effect'] or owner_requested or d.get('action_origin') in {'harness','parent_query_revalidation','harness_recovery'}
                    or category=='ACCESS_BLOCKED' or relations.enabled(d) or d['contract_errors']>=2):
                d['stop_reason']=category; stop=True
        d.pop('action',None); d.pop('action_origin',None)
        full_delivery.revised(d,store,previous_requirements_sha256)
        store.save(d)
        if pause_after and d['tool_calls']>=pause_after and not stop:
            d['stop_reason']='PAUSED_CHECKPOINT'; stop=True
        return {'data':d,'stop':stop}

    def reporting(s):
        d=s['data']
        if d.get('stop_reason') not in {'PAUSED_CHECKPOINT','WAITING_INDEPENDENT_ACCEPTANCE_REVIEW',recovery.WAITING,full_delivery.WAITING}: d['done']=True
        store.save(d); result=report(d,store.run_id)
        store.append(identity,'report',result)
        return {'data':d,'stop':True}

    graph=StateGraph(GraphState)
    for name,node in [('delivery_review',delivery_review),('recovery',recover_plan),('review',independent_review),('propose',propose),('prepare',prepare_approved),('validate',validate_artifact),('revalidate',revalidate_query),('gate',gate),('execute',execute),('report',reporting)]: graph.add_node(name,node)
    graph.add_conditional_edges(START,lambda s:next_work(s['data']))
    graph.add_conditional_edges('delivery_review',lambda s:'report' if s['stop'] else next_work(s['data']))
    graph.add_conditional_edges('review',lambda s:'report' if s['stop'] else next_work(s['data']))
    graph.add_conditional_edges('recovery',lambda s:'report' if s['stop'] else 'gate')
    graph.add_edge('prepare','gate')
    graph.add_edge('validate','gate')
    graph.add_edge('revalidate','gate')
    graph.add_conditional_edges('propose',lambda s:'report' if s['stop'] else 'gate')
    graph.add_conditional_edges('gate',lambda s:'report' if s['stop'] else 'execute')
    graph.add_conditional_edges('execute',lambda s:'report' if s['stop'] else next_work(s['data']))
    graph.add_edge('report',END)
    final=graph.compile().invoke({'data':state,'stop':False},{'recursion_limit':180})
    return report(final['data'],store.run_id)
