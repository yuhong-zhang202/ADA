"""Public grouping guidance and reversible host-error projection.

No business relation is selected here. The frozen wire and repair edit mask
remain authoritative; canonical host diagnostics must name the same raw leaf.
"""
import copy
from dataclasses import replace
import json

from ada.adapters.contract_repair import ContractError, ErrorReport, report_errors
from ada.domain.mapping_representation import STRICT, validate_policy, raw_path


def apply_payload(payload, policy):
    validate_policy(policy)
    if policy == STRICT:
        return payload
    result = copy.deepcopy(payload)
    system = result['messages'][0]['content']
    # Replace only our fixed host instructions, never normal source material.
    system = system.replace('plan item IDs, mapping item IDs, finding IDs and disposition issue IDs',
                            'plan item IDs, finding IDs and disposition issue IDs')
    system = system.replace('Mappings cover the complete merged plan exactly once.',
                            'After grouping, mappings cover the complete merged plan exactly once.')
    tools = result['response_format']['json_schema']['schema']['properties']['tool'].get('enum', [])
    if any(tool in {'draft_related_requirements', 'repair_relations'} for tool in tools):
        system += (
            ' Mapping representation mapping-groups-v1: parameters.mappings may use several rows '
            'with the same item_id within this response. The host groups those rows in first-item '
            'order and concatenates targets in original order, without selecting, changing, '
            'deduplicating or dropping any target. The raw response still has at most 96 mapping '
            'rows, each with 1 to 8 targets; each resulting item must contain 1 to 8 distinct '
            'requirement_id/field/index triples. A duplicate target or larger group is rejected. '
            'Resubmission replaces that item with the complete target list from this response; '
            'it never unions targets from earlier batches. Final repair must cover every merged '
            'plan item once after grouping. All other shape, reference, business and permission '
            'checks remain mandatory; grouping does not prove semantic coverage.')
    result['messages'][0]['content'] = system
    return result


def metadata(policy, receipt):
    validate_policy(policy)
    return {} if policy == STRICT else {'mapping_policy': policy, 'mapping_receipt': copy.deepcopy(receipt)}


def wire_diagnostics(result, receipt):
    """Map fresh canonical diagnostics back to exact original response leaves.

    Ambiguous row/item paths are deliberately ineligible for correction. The
    schema diagnostics are already raw-wire paths and must not call this helper.
    """
    if receipt is None:
        return result
    original = result if isinstance(result, ErrorReport) else report_errors(result)
    errors = []
    for error in original.errors:
        try:
            path = raw_path(receipt, error.path)
            target = replace(error.target, path=path) if error.target is not None else None
            errors.append(replace(error, path=path, target=target))
        except ValueError:
            errors.append(ContractError((), 'mapping_diagnostic_not_uniquely_reversible',
                'This canonical diagnostic cannot identify one original wire location; no correction is authorized.',
                'global'))
    mapped = report_errors(errors, skipped_checks=original.skipped_checks)
    if original.truncated:
        # Never turn a previously truncated diagnosis into correction permission.
        feedback = json.loads(mapped.feedback_json)
        feedback.update(truncated=True, total_errors=max(original.total_errors, mapped.total_errors))
        mapped = replace(mapped, truncated=True, total_errors=feedback['total_errors'],
                         feedback_json=json.dumps(feedback, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    return mapped
