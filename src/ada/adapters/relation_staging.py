"""Shared target grammar over immutable ordered slots, never one grammar per ID."""
import copy

from ada.adapters import relation_contract_v2 as v2
from ada.adapters.cloud import ModelCallError
from ada.domain import relation_staging as contract
from ada.domain.reference_policy import ANCHORED
from ada.domain import source_obligations as sources


def instructions():
    result = dict(v2.instructions_for_policy(ANCHORED))
    result['relation_repair'] = (
        'Revise content only. Compare the complete normal specification, critique and definitions. '
        'Return explicit requirement and plan upserts and exactly one disposition per finding. '
        'Omitted definitions are retained without deletion. Preserve all existing IDs, clause references and coverage. '
        'Additions must have unique IDs; merged limits remain 40 requirements, 32 operations and 64 relations. '
        'Dependencies must exist in the merged candidate and cannot refer to self. '
        'All dispositions require normal authority; accept requires an actual affected definition change. '
        'Reject incorrect criticism with normal basis; unresolved uncertainty stays unresolved. '
        'Critique anchors refer to whole requirements; targets refer to actual frozen content. Neither proves the criticism. '
        'Do not return mappings in this step: the host freezes the complete merged candidate before a separate target selection. '
        'This provisional content cannot receive PASS/FIXED or data BLOCKED.' + v2.COMMON_RULES)
    result['relation_mapping'] = (
        'Select final content targets for EVERY frozen plan item. mapping_slots is the immutable ordered list of plan IDs. '
        'selections[i] is the nonempty target list for mapping_slots[i]. Return exactly one slot per supplied ID in the same order. '
        'Do not output plan IDs or change candidate definitions, plan items or slot order. '
        'Explicitly select requirement_id, field and index for each target from the supplied complete final candidate. '
        'Scalar fields require null; list fields require an existing zero-based index; empty lists cannot be targeted. '
        'Every slot permits the same complete legal target domain; no target is recommended. '
        'Use normal specification and rules to assess whether selected content actually expresses the plan relation. '
        'A structurally valid mapping is not semantic acceptance. The host binds exactly your selections and never guesses.'
        + v2.COMMON_RULES)
    return result


def schema(envelope):
    s = envelope['state']; phase = s['phase']
    if phase != 'relation_mapping':
        result = v2.schema(envelope)
        if phase == 'relation_repair':
            action = result['json_schema']['schema']
            action['properties']['tool'] = {'enum': ['revise_relation_content']}
            p = action['properties']['parameters']
            p['properties'].pop('mappings'); p['required'].remove('mappings')
        if s.get(sources.KEY) == sources.POLICY and phase in {'relation_plan','relation_critique'}:
            tool = contract.PHASE_TO_TOOL[phase]
            key = sources.PLAN_KEY if phase=='relation_plan' else sources.REVIEW_KEY
            rows = sources.rows_schema(tool, s['normal_source_ids'])
            if phase == 'relation_critique':
                from ada.adapters.relation_reasoning import requirement_shape
                targets = rows['items']['properties']['requirement_targets']
                variants = v2._frozen_target_branches(contract.v2.TARGET,s['requirements'],requirement_shape(envelope))
                if variants: targets['items'] = {'anyOf':variants}
                else: targets['maxItems'] = 0
            parameters = result['json_schema']['schema']['properties']['parameters']
            parameters['properties'][key] = rows
            parameters['required'].append(key)
        result['json_schema']['name'] = 'ada_relation_action_v3'
        return result
    from ada.adapters.relation_reasoning import requirement_shape
    slots = s['mapping_slots']
    expected = [item['id'] for kind in ('operations', 'relations') for item in s['relation_plan'][kind]]
    if slots != expected or len(slots) != len(set(slots)) or not 1 <= len(slots) <= 96:
        raise ModelCallError('relation_mapping_slots_changed')
    target = contract.v2.TARGET
    variants = v2._frozen_target_branches(target, s['requirements'], requirement_shape(envelope))
    if not variants:
        raise ModelCallError('relation_mapping_targets_empty')
    p = contract.v2.obj(staged_sha256={'enum': [s['staged_sha256']]},
        selections=contract.v2.arr(contract.v2.arr({'anyOf': variants}, 8, 1), len(slots), len(slots)))
    return {'type': 'json_schema', 'json_schema': {'name': 'ada_relation_action_v3', 'strict': True,
        'schema': contract.v2.obj(reason=contract.v2.txt(600), evidence_ids=contract.v2.arr(contract.v2.txt(), 0),
            tool={'enum': ['select_relation_targets']}, parameters=p)}}
