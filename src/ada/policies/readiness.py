"""Exact tool, stage, reference and scoped plan gates for readiness-v1."""
from ada.domain.readiness import TOOLS,tool_contract
from ada.adapters.knowledge import KNOWLEDGE_TOOLS,KNOWLEDGE_PHASES


def check(action,state):
    from ada.state.gate_a_delivery import enabled as delivery_enabled
    if delivery_enabled(state) and state['tool_calls']>=40:
        return False,'tool_budget_exhausted'
    from ada.state.relation_reasoning import gate
    decision=gate(action,state)
    if decision is not None: return decision
    if action.tool not in TOOLS:
        return False,'tool_not_allowed'
    if set(action.parameters)!=set(tool_contract(action.tool,state.get('manifest',{}).get('requirement_traceability',False),state.get('manifest',{}).get('clause_drafting',False),state.get('manifest',{}).get('analysis_reference_mode','quote'),state.get('manifest',{}).get('clause_requirement_review',False),state.get('manifest',{}).get('condition_review_mode','legacy'))):
        return False,'exact_parameters_required'
    known={e['id'] for e in state['evidence']}
    if not set(action.evidence_ids)<=known:
        return False,'unknown_evidence_reference'
    if not action.reason.strip(): return False,'specific_uncertainty_required'
    if state['tool_calls']>=40:
        return False,'tool_budget_exhausted'
    from ada.state.reference_delivery import allowed
    decision=allowed(action,state)
    if decision is not None: return decision
    if action.tool=='read_knowledge_document':
        return False,'whole_document_requires_delivery_workflow'
    if action.tool in KNOWLEDGE_TOOLS:
        config=state.get('manifest',{}).get('knowledge')
        if not config or state['phase'] not in KNOWLEDGE_PHASES:
            return False,'knowledge_stage_not_authorized'
        if state.get('knowledge_calls',0)>=config['max_calls']:
            return False,'knowledge_tool_budget_exhausted'
        return True,'authorized_readonly_knowledge'
    if action.tool=='clarify_rules':
        from ada.state.readiness_recovery import enabled
        return (enabled(state) and state['phase'] in {'investigation','resolution'} and not state.get('plan')
                and state.get('alignments',0)<state.get('manifest',{}).get('plan',{}).get('max_owner_calls_per_run',2),
                'clarification_requires_authorized_investigation')
    if state['phase']=='requirements':
        return (action.tool=='draft_requirements','requirements_first')
    if state['phase']=='requirement_analysis':
        return (action.tool=='analyze_requirements' and (bool(action.evidence_ids) or state.get('manifest',{}).get('clause_drafting') and not state['requirements']),'clause_analysis_required')
    if state['phase']=='requirement_review':
        return (action.tool=='review_requirements' and bool(action.evidence_ids),'complete_draft_review_required')
    if not state['discovered']:
        return (action.tool=='discover_sources','discovery_required')
    if action.tool in {'draft_requirements','analyze_requirements','review_requirements','discover_sources'}:
        return False,'phase_already_completed'
    if action.tool not in {'retrieve_evidence','finish'} and not action.evidence_ids:
        return False,'evidence_required'
    if action.tool=='refine_requirements':
        if state.get('plan') or state.get('requirements_refined'):
            return False,'requirement_revision_phase_completed'
        if not any(e['tool']=='inspect_source' for e in state['evidence']):
            return False,'investigate_before_refinement'
    if action.tool=='align_plan' and not state.get('requirements_refined'):
        return False,'requirements_review_required'
    if action.tool=='prepare_view':
        if not state.get('plan') or not state.get('approval') or action.parameters['plan_id']!=state['plan']['id']:
            return False,'approved_plan_required'
        if state.get('artifact'): return False,'effect_already_completed'
    if action.tool=='align_plan' and state.get('artifact'):
        return False,'prepared_run_requires_new_version'
    if action.tool=='accept_requirements' and not state.get('plan'):
        return False,'confirmed_requirement_bindings_required'
    return True,'allowed'
