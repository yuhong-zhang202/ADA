"""Versioned grouping of explicit mapping edges, without choosing any edge.

This module receives an already parsed Action, not provider response text. Strict
JSON/response limits still precede it; complete reference, business and permission
validation still follows it. It has no source, state, ledger or model access.
"""
import copy
import re

from ada.adapters.catalog import canonical, digest
from ada.domain import relation_contract_v2 as contract

STRICT = 'mapping-rows-v1'
GROUPED = 'mapping-groups-v1'
RECEIPT_VERSION = 'mapping-normalization-receipt-v1'
TOOLS = frozenset(('draft_related_requirements', 'repair_relations'))
_PREFIX = ('parameters', 'mappings')
_TARGET_FIELDS = frozenset(('requirement_id', 'field', 'index'))
_RECEIPT_FIELDS = frozenset(('version', 'policy', 'tool', 'raw_action_sha256',
    'canonical_action_sha256', 'raw_mapping_count', 'canonical_mapping_count', 'positions'))
_POSITION_FIELDS = frozenset(('raw_mapping_index', 'canonical_mapping_index',
    'raw_target_count', 'canonical_target_indices'))


def validate_policy(value):
    if not isinstance(value, str) or value not in (STRICT, GROUPED):
        raise ValueError('mapping_policy_unknown')
    return value


def policy_from_manifest(manifest):
    if not isinstance(manifest, dict):
        raise ValueError('mapping_manifest_type')
    return validate_policy(manifest['mapping_policy'] if 'mapping_policy' in manifest else STRICT)


def normalize(action, policy=STRICT):
    """Return a detached Action and, for opted-in mapping tools, its receipt.

    Grouping is confined to this response. Existing checkpoint mappings never
    enter this function, so resubmitted items retain the host's replacement
    semantics. Unknown but well-shaped IDs are left for full host validation.
    """
    validate_policy(policy)
    result = copy.deepcopy(action)
    if policy == STRICT:
        return result, None
    if not isinstance(action, dict):
        raise ValueError('mapping_action_type')
    if not isinstance(action.get('tool'), str):
        raise ValueError('mapping_action_tool_type')
    if action['tool'] not in TOOLS:
        return result, None
    parameters = action.get('parameters')
    if not isinstance(parameters, dict) or 'mappings' not in parameters:
        raise ValueError('mapping_parameters_shape')
    rows = parameters['mappings']
    minimum = 1 if action['tool'] == 'repair_relations' else 0
    # Validate the entire raw representation first. Grouping must not hide an
    # extra field, an overlong row, or more than the original 96 wire rows.
    try:
        contract.shape(rows, contract.arr(contract.MAPPING, 96, minimum))
    except (ValueError, TypeError):
        raise ValueError('mapping_wire_shape') from None
    groups, indices, positions = [], {}, []
    for raw_index, row in enumerate(rows):
        identifier = row['item_id']
        if identifier not in indices:
            indices[identifier] = len(groups)
            groups.append({'item_id': identifier, 'targets': []})
        group_index = indices[identifier]
        targets = groups[group_index]['targets']
        start = len(targets)
        targets.extend(copy.deepcopy(row['targets']))
        positions.append({'raw_mapping_index': raw_index,
            'canonical_mapping_index': group_index,
            'raw_target_count': len(row['targets']),
            'canonical_target_indices': list(range(start, len(targets)))})
    for group in groups:
        targets = group['targets']
        if len(targets) > 8:
            raise ValueError('mapping_group_target_limit')
        selected = [(t['requirement_id'], t['field'], t['index']) for t in targets]
        if len(set(selected)) != len(selected):
            raise ValueError('mapping_group_duplicate_target')
    result['parameters']['mappings'] = groups
    receipt = {'version': RECEIPT_VERSION, 'policy': policy, 'tool': action['tool'],
        'raw_action_sha256': digest(action), 'canonical_action_sha256': digest(result),
        'raw_mapping_count': len(rows), 'canonical_mapping_count': len(groups),
        'positions': positions}
    return result, receipt


def verify_receipt(raw_action, canonical_action, receipt, policy=STRICT):
    """Recompute from raw Action; stored receipts are not authority themselves."""
    expected_action, expected_receipt = normalize(raw_action, policy)
    if (canonical(expected_action) != canonical(canonical_action)
            or canonical(expected_receipt) != canonical(receipt)):
        raise ValueError('mapping_receipt_mismatch')
    return True


def _integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _positions(receipt):
    """Check a receipt's complete coordinate shape, not its source authenticity."""
    if (not isinstance(receipt, dict) or set(receipt) != _RECEIPT_FIELDS
            or receipt['version'] != RECEIPT_VERSION or receipt['policy'] != GROUPED
            or not isinstance(receipt['tool'], str) or receipt['tool'] not in TOOLS
            or any(not isinstance(receipt[key], str)
                   or not re.fullmatch('[0-9a-f]{64}', receipt[key])
                   for key in ('raw_action_sha256', 'canonical_action_sha256'))):
        raise ValueError('mapping_receipt_shape')
    raw_count, group_count = receipt['raw_mapping_count'], receipt['canonical_mapping_count']
    minimum = 1 if receipt['tool'] == 'repair_relations' else 0
    if (not _integer(raw_count, minimum, 96) or not _integer(group_count, minimum, raw_count)
            or not isinstance(receipt['positions'], list) or len(receipt['positions']) != raw_count):
        raise ValueError('mapping_receipt_shape')
    rows_by_group, targets = {}, {}
    for raw_index, position in enumerate(receipt['positions']):
        if (not isinstance(position, dict) or set(position) != _POSITION_FIELDS
                or type(position['raw_mapping_index']) is not int
                or position['raw_mapping_index'] != raw_index
                or not _integer(position['canonical_mapping_index'], 0, group_count - 1)
                or not _integer(position['raw_target_count'], 1, 8)
                or not isinstance(position['canonical_target_indices'], list)):
            raise ValueError('mapping_receipt_positions')
        group = position['canonical_mapping_index']
        if group not in rows_by_group:
            if group != len(rows_by_group):
                raise ValueError('mapping_receipt_group_order')
            rows_by_group[group], targets[group] = [], {}
        start = len(targets[group])
        expected = list(range(start, start + position['raw_target_count']))
        if (any(type(i) is not int for i in position['canonical_target_indices'])
                or position['canonical_target_indices'] != expected or start + len(expected) > 8):
            raise ValueError('mapping_receipt_positions')
        rows_by_group[group].append(raw_index)
        for raw_target, target_index in enumerate(expected):
            targets[group][target_index] = (raw_index, raw_target)
    if len(rows_by_group) != group_count:
        raise ValueError('mapping_receipt_group_count')
    return rows_by_group, targets


def raw_path(receipt, canonical_path):
    """Map an exact canonical location to one original location, or refuse.

    Call verify_receipt before using a persisted receipt. A freshly returned
    normalize receipt is already derived from the caller's exact raw Action.
    Paths outside mappings are unchanged. A grouped item_id has several raw
    locations; selecting one would guess, so no repair target is returned.
    """
    rows, targets = _positions(receipt)
    if (not isinstance(canonical_path, tuple)
            or any(not ((isinstance(p, str) and p) or (type(p) is int and p >= 0))
                   for p in canonical_path)):
        raise ValueError('mapping_canonical_path')
    if canonical_path[:2] != _PREFIX:
        return canonical_path
    suffix = canonical_path[2:]
    if not suffix:
        if receipt['raw_mapping_count'] != receipt['canonical_mapping_count']:
            raise ValueError('mapping_inverse_ambiguous')
        return canonical_path
    group = suffix[0]
    if type(group) is not int or group not in rows:
        raise ValueError('mapping_canonical_path')
    if len(suffix) == 1 or suffix[1:] in (('item_id',), ('targets',)):
        if len(rows[group]) != 1:
            raise ValueError('mapping_inverse_ambiguous')
        return _PREFIX + (rows[group][0],) + suffix[1:]
    if (len(suffix) not in (3, 4) or suffix[1] != 'targets'
            or type(suffix[2]) is not int or suffix[2] not in targets[group]
            or len(suffix) == 4 and suffix[3] not in _TARGET_FIELDS):
        raise ValueError('mapping_canonical_path')
    raw_row, raw_target = targets[group][suffix[2]]
    return _PREFIX + (raw_row, 'targets', raw_target) + suffix[3:]
