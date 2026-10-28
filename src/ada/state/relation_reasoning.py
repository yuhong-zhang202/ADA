"""Optional pre-discovery stages in the existing readiness graph, not a new agent."""
import copy
from ada.adapters.catalog import digest
from ada.domain import relation_reasoning as contract
from ada.domain.readiness import DataRequirement, MAX_REQUIREMENTS, validate_scope
from ada.domain.requirement_drafting import append_clause_batch
from ada.domain.relation_staging import VERSION as STAGED, PHASE_TO_TOOL as STAGED_PHASES, ALL_TOOLS


def phases(state):
    return STAGED_PHASES if state.get("manifest",{}).get("relation_reasoning")==STAGED else contract.PHASE_TO_TOOL


def enabled(state):
    return state.get('manifest',{}).get('relation_reasoning') in {contract.VERSION,'relation-reasoning-v2',STAGED}


def validate(manifest):
    from ada.adapters.relation_representation import validate_manifest
    validate_manifest(manifest)
    from ada.domain.source_obligations import validate_policy
    validate_policy(manifest)
    if 'relation_reasoning' not in manifest: return
    if (manifest['relation_reasoning'] not in {contract.VERSION,'relation-reasoning-v2',STAGED} or manifest.get('candidate_lineage')
            or manifest.get('reference_delivery', {}).get('arm') != 'B'
            or not all(manifest.get(k) for k in ('requirement_analysis', 'requirement_traceability',
                                                'clause_drafting', 'clause_requirement_review'))):
        raise ValueError('relation_configuration_invalid')
    if manifest['relation_reasoning']==STAGED:
        from ada.domain.reference_policy import ANCHORED, policy_from_manifest
        if policy_from_manifest(manifest)!=ANCHORED:
            raise ValueError('relation_staging_requires_anchors')


def initialize(state):
    if enabled(state): state['phase'] = 'relation_plan'


def context(source, state):
    if state["manifest"].get("relation_reasoning")==STAGED:
        from ada.state.relation_staging import context as staged_context
        return staged_context(source,state)
    if state['manifest'].get('relation_reasoning')=='relation-reasoning-v2':
        from ada.state.relation_contract_v2 import context as v2_context
        return v2_context(source,state)
    phase = state['phase']
    if not enabled(state) or phase not in contract.PHASE_TO_TOOL: return None
    if not state.get('method_reference'): raise ValueError('relation_method_required')
    result = {'role': 'ada', 'specification': dict(source.specification,
        method_reference_design_convention=copy.deepcopy(state['method_reference'])),
        'state': {'phase': phase, 'relation_reasoning': contract.VERSION,
            'validation_scope': state['manifest'].get('validation_scope'),
            'requirements': copy.deepcopy(state['requirements']),
            'requirements_sha256': digest(state['requirements']),
            'known_evidence': [], 'knowledge': state['manifest'].get('knowledge'),
            'calls_remaining': state['manifest']['plan']['max_proposals_per_run'] - state['model_calls']},
        'observations': [], 'documents': {}}
    s = result['state']
    # Deliberate whitelist. The critic cannot see prior plans or self-review/evidence.
    if phase in {'relation_draft', 'relation_repair'}:
        s['relation_plan'] = copy.deepcopy(state['relation_plan'])
        s['plan_sha256'] = digest(state['relation_plan'])
    if phase == 'relation_draft':
        s['current_clause'] = source.specification['clauses'][len(state.get('drafted_clause_ids', []))]
    if phase == 'relation_repair':
        s['relation_critique'] = copy.deepcopy(state['relation_critique'])
        s['critique_sha256'] = digest(state['relation_critique'])
    return result


def gate(action, state):
    if not enabled(state):
        return (False, 'relation_mode_required') if action.tool in ALL_TOOLS else None
    expected = phases(state).get(state['phase'])
    if not expected:
        from ada.state.gate_a_delivery import enabled as delivery_enabled
        if delivery_enabled(state) and state.get('delivery_review'):
            return (False, 'relation_prefix_closed') if action.tool in ALL_TOOLS else None
        return False, 'relation_prefix_closed'
    if action.tool != expected: return False, 'relation_stage_required'
    # Normal spec is source material, not fabricated host Evidence.
    if action.evidence_ids: return False, 'relation_no_evidence_aliases_exposed'
    if state['tool_calls'] >= state['manifest']['plan']['max_proposals_per_run']:
        return False, 'relation_tool_limit'
    if not action.reason.strip(): return False, 'specific_uncertainty_required'
    return True, 'relation_candidate_only'


def apply(state, action, specification):
    """Compute in a detached state; failed validations never mutate live definitions."""
    if state['manifest'].get('relation_reasoning')==STAGED:
        from ada.state.relation_staging import apply as staged_apply
        return staged_apply(state,action,specification)
    if state['manifest'].get('relation_reasoning')=='relation-reasoning-v2':
        from ada.state.relation_contract_v2 import apply as v2_apply
        return v2_apply(state,action,specification)
    from ada.adapters.relation_reasoning import requirement_shape
    schema = contract.parameters_schema(action.tool, requirement_shape())
    contract.shape(action.parameters, schema)
    s = copy.deepcopy(state); p = action.parameters; tool = action.tool
    if tool == 'plan_relations':
        contract.validate_plan(p['plan'], specification)
        s['relation_plan'] = copy.deepcopy(p['plan']); s['phase'] = 'relation_draft'
    elif tool == 'draft_related_requirements':
        reqs = [DataRequirement.parse(v, {c['id'] for c in specification['clauses']}).record() for v in p['requirements']]
        merged, completed, complete = append_clause_batch(specification, s['manifest'].get('validation_scope'),
            s.get('drafted_clause_ids', []), s['requirements'], reqs)
        if len(merged) > MAX_REQUIREMENTS: raise ValueError('requirement_count')
        ids = {r['id'] for r in merged}
        if any(not set(r['dependencies']) <= ids or r['id'] in r['dependencies'] for r in merged):
            raise ValueError('requirement_dependencies')
        existing = s.get('relation_mappings', [])
        # A later clause can add targets to an earlier relation; every retained target
        # is revalidated against complete current definitions.
        combined = {m['item_id']: m for m in existing}
        if len({m['item_id'] for m in p['mappings']}) != len(p['mappings']):
            raise ValueError('relation_mapping_duplicate')
        combined.update({m['item_id']: m for m in p['mappings']})
        mapping = contract.validate_mappings(list(combined.values()), s['relation_plan'], merged, complete=False)
        if complete: validate_scope(merged, s['manifest'].get('validation_scope'))
        s.update(requirements=merged, drafted_clause_ids=completed, relation_mappings=list(combined.values()),
                 relation_mapping_receipt=mapping, phase='relation_critique' if complete else 'relation_draft')
        if complete: s['relation_initial_draft'] = copy.deepcopy(merged)
    elif tool == 'critique_relations':
        if p['requirements_sha256'] != digest(s['requirements']): raise ValueError('relation_stale_critique')
        contract.validate_critique(p['critique'], s['requirements'], specification)
        s['relation_critique'] = copy.deepcopy(p['critique']); s['phase'] = 'relation_repair'
    elif tool == 'repair_relations':
        reqs, plan, mapping, dispositions = contract.apply_repair(s, p, specification)
        s.setdefault('relation_versions', []).append({'plan': copy.deepcopy(s['relation_plan']),
            'requirements': copy.deepcopy(s['requirements'])})
        s.update(requirements=reqs, relation_plan=plan, relation_mapping_receipt=mapping,
                 relation_dispositions=dispositions, phase='relation_complete', done=True,
                 stop_reason='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED')
        # No approval/acceptance survives any candidate revision, even a retained one.
        for key in ('plan', 'approval', 'acceptance_plan', 'acceptance', 'before', 'artifact'):
            s.pop(key, None)
    else: raise ValueError('relation_tool_unknown')
    state.clear(); state.update(s)
    return {'candidate_only': True, 'formal_acceptance': False, 'phase': state['phase'],
            'requirements_sha256': digest(state['requirements']), 'count': len(state['requirements']),
            'plan_sha256': digest(state.get('relation_plan')), 'critique_sha256': digest(state.get('relation_critique'))}
