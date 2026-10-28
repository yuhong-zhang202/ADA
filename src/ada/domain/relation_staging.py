"""Explicit content revision, followed by model-selected targets in frozen slots.

No association is inferred. A staged candidate is not a committed requirement
set, review decision or data acceptance. Old contracts remain independently usable.
"""
import copy

from ada.adapters.catalog import digest
from ada.domain import relation_contract_v2 as v2
from ada.domain.reference_policy import ANCHORED

VERSION = 'relation-reasoning-v3'
PHASE_TO_TOOL = dict(v2.PHASE_TO_TOOL, relation_repair='revise_relation_content',
                     relation_mapping='select_relation_targets')
TOOLS = set(PHASE_TO_TOOL.values())
ALL_TOOLS = TOOLS | set(v2.TOOLS)


def parameters_schema(tool, requirement_schema, *, reference_policy=ANCHORED):
    if tool == 'revise_relation_content':
        schema = copy.deepcopy(v2.parameters_schema('repair_relations', requirement_schema,
                                                   reference_policy=reference_policy))
        schema['properties'].pop('mappings'); schema['required'].remove('mappings')
        return schema
    if tool == 'select_relation_targets':
        return v2.obj(staged_sha256=v2.txt(64), selections=v2.arr(v2.arr(v2.TARGET, 8, 1), 96, 1))
    if tool not in TOOLS:
        raise ValueError('relation_tool_unknown')
    return v2.parameters_schema(tool, requirement_schema, reference_policy=reference_policy)


def stage(state, parameters, specification):
    """Reconstructible receipt binds the complete pre-state and explicit upserts."""
    requirements, plan, basis = v2.merge_repair_content(state, parameters, specification)
    dispositions, basis = v2.bind_dispositions(state, parameters, specification, requirements, basis)
    slots = [item['id'] for kind in ('operations', 'relations') for item in plan[kind]]
    body = {'version': VERSION, 'source_version': state['source_version'],
            'specification_sha256': digest(specification), 'manifest_sha256': digest(state['manifest']),
            'method_sha256': digest(state['method_reference']),
            'content_parameters': copy.deepcopy(parameters),
            'requirements': requirements, 'plan': plan, 'dispositions': dispositions,
            'basis_receipt': basis, 'slots': slots, 'formal_acceptance': False}
    from ada.domain.source_obligations import KEY, POLICY
    if state['manifest'].get(KEY) == POLICY:
        body['source_review_receipts'] = {key:copy.deepcopy(state[key])
            for key in ('source_obligation_plan','source_obligation_review')}
    return dict(body, sha256=digest(body))


def verify_stage(state, specification):
    staged = state['relation_staging']
    expected = stage(state, staged['content_parameters'], specification)
    if staged != expected:
        raise ValueError('relation_staged_candidate_changed')
    return copy.deepcopy(expected)


def bind_selections(state, parameters, specification):
    # The workflow owns this already validated state; the model output boundary
    # checks its frozen binding and explicit selections only.
    staged = copy.deepcopy(state['relation_staging'])
    if parameters['staged_sha256'] != staged['sha256']:
        raise ValueError('relation_staged_binding_changed')
    selected = parameters['selections']
    if len(selected) != len(staged['slots']):
        raise ValueError('relation_slot_count')
    mappings = [{'item_id': slot, 'targets': copy.deepcopy(targets)}
                for slot, targets in zip(staged['slots'], selected)]
    receipt = v2.validate_mappings(mappings, staged['plan'], staged['requirements'], complete=True)
    return staged, mappings, receipt
