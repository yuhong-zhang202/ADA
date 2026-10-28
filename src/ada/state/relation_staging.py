"""Two durable transitions; a failed mapping never commits provisional content."""
import copy

from ada.adapters.catalog import digest
from ada.domain import relation_staging as contract
from ada.state import relation_contract_v2 as v2


def context(source, state):
    phase = state['phase']
    if phase not in contract.PHASE_TO_TOOL:
        return None
    if phase != 'relation_mapping':
        result = v2.context(source, state)
        result['state']['relation_reasoning'] = contract.VERSION
        return result
    staged = copy.deepcopy(state['relation_staging'])
    # Internal state was validated at transition or checkpoint import; projection
    # only serializes it. Do not re-run content validators at every layer.
    # Complete normal documents and candidate; critique/dispositions are frozen
    # receipts, not a second opportunity to revise definitions in this step.
    result = v2.context(source, dict(state, phase='relation_plan'))
    result['state'].update(phase=phase, relation_reasoning=contract.VERSION,
        requirements=staged['requirements'], requirements_sha256=digest(staged['requirements']),
        relation_plan=staged['plan'], plan_sha256=digest(staged['plan']),
        mapping_slots=staged['slots'], staged_sha256=staged['sha256'])
    return result


def apply(state, action, specification):
    if action.tool in {'plan_relations', 'draft_related_requirements', 'critique_relations'}:
        return v2.apply(state, action, specification)
    from ada.adapters.relation_reasoning import requirement_shape
    schema = contract.parameters_schema(action.tool, requirement_shape())
    contract.v2.shape(action.parameters, schema)
    s = copy.deepcopy(state)
    if action.tool == 'revise_relation_content':
        if s.get('relation_staging') is not None:
            raise ValueError('relation_staging_already_exists')
        s['relation_staging'] = contract.stage(s, action.parameters, specification)
        s['phase'] = 'relation_mapping'
    elif action.tool == 'select_relation_targets':
        staged, mappings, receipt = contract.bind_selections(s, action.parameters, specification)
        s.setdefault('relation_versions', []).append({
            'plan': copy.deepcopy(s['relation_plan']), 'requirements': copy.deepcopy(s['requirements']),
            'basis_receipt': copy.deepcopy(s.get('relation_basis_receipt')),
            'mapping_receipt': copy.deepcopy(s.get('relation_mapping_receipt')),
            'critique_receipt': copy.deepcopy(s.get('relation_critique_receipt'))})
        s.update(requirements=staged['requirements'], relation_plan=staged['plan'],
            relation_mappings=mappings, relation_mapping_receipt=receipt,
            relation_basis_receipt=staged['basis_receipt'], relation_dispositions=staged['dispositions'],
            phase='relation_complete', done=True, stop_reason='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED')
        from ada.state.gate_a_delivery import candidate_ready
        candidate_ready(s)
        for key in ('plan', 'approval', 'acceptance_plan', 'acceptance', 'before', 'artifact'):
            s.pop(key, None)
    else:
        raise ValueError('relation_tool_unknown')
    state.clear(); state.update(s)
    return {'candidate_only': True, 'formal_acceptance': False, 'phase': state['phase'],
            'requirements_sha256': digest(state['requirements']), 'count': len(state['requirements']),
            'plan_sha256': digest(state.get('relation_plan')), 'critique_sha256': digest(state.get('relation_critique')),
            'staged_sha256': state['relation_staging']['sha256']}
