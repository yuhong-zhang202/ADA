"""Lossless references for repeated context, never executable model actions."""
import copy

from ada.adapters.catalog import canonical
from ada.domain.requirement_trace import FIELDS


ENCODING = 'readiness-lossless-references-v1'
METADATA = 'projection_references'
REQUIREMENT_FIELDS = frozenset(('id', 'capability', 'description', 'entities', 'information',
    'relationships', 'freshness', 'source_conditions', 'dependencies', 'acceptance',
    'criticality', 'alternative', 'specification_refs', 'coverage'))
INSTRUCTION = (
    'Context projection only; these references are not executable actions or accepted proposals. '
    'For each marked rejected requirement, reconstruct the original object by copying ONLY copy_fields '
    'from the complete current requirement identified by current_requirement_id, then adding literal_fields. '
    'Fields absent from both stay absent; do not fill missing fields. '
    'At each marked trace quote path [resolution index,target index], copy the exact current field '
    'selected by that target: null index means the whole field, integer index means that list item. '
    'Preserve value types and list order. Unmarked entries and stale quotes remain literal. '
    'Return the original action contract, never this projection encoding.')
_MISSING = object()


def _bytes(value):
    try:
        return canonical(value)
    except (TypeError, ValueError):
        return None


def _full_requirements(state):
    ids, rows = state.get('full_definition_ids'), state.get('requirements')
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids) or not isinstance(rows, list):
        return {}
    found, duplicate = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            continue
        rid = row['id']
        if rid in found:
            duplicate.add(rid)
        found[rid] = row
    return {rid: row for rid, row in found.items() if rid in ids and rid not in duplicate
            and REQUIREMENT_FIELDS <= set(row)}


def _target_value(target, current):
    if not isinstance(target, dict) or not isinstance(target.get('requirement_id'), str):
        return _MISSING
    requirement = current.get(target['requirement_id'])
    field, index = target.get('field'), target.get('index', _MISSING)
    if requirement is None or not isinstance(field, str) or field not in FIELDS or field not in requirement:
        return _MISSING
    value = requirement[field]
    if index is None:
        return value
    if type(index) is int and isinstance(value, list) and 0 <= index < len(value):
        return value[index]
    return _MISSING


def compact_repeated_context(envelope, *, include_trace_quotes=False):
    """Return a smaller reversible context, or the unchanged input if not useful.

    Only the caller decides whether its existing input budget requires this.
    No source observation, current requirement, or rejected field is discarded.
    """
    state = envelope.get('state')
    original = _bytes(envelope)
    if not isinstance(state, dict) or METADATA in state or original is None:
        return envelope
    current = _full_requirements(state)
    if not current:
        return envelope
    output = copy.deepcopy(envelope)
    projected = output['state']
    metadata = {'encoding': ENCODING, 'rejected_requirement_indices': [],
                'trace_quote_paths': [], 'instruction': INSTRUCTION}
    rejected = projected.get('rejected_proposal')
    parameters = rejected.get('parameters') if isinstance(rejected, dict) else None
    requirements = parameters.get('requirements') if isinstance(parameters, dict) else None
    if isinstance(requirements, list):
        for index, row in enumerate(requirements):
            if not isinstance(row, dict) or not isinstance(row.get('id'), str):
                continue
            reference = current.get(row['id'])
            if reference is None:
                continue
            copied = sorted(key for key, value in row.items() if isinstance(key, str)
                            and key in reference and _bytes(value) == _bytes(reference[key])
                            and _bytes(value) is not None)
            if not copied:
                continue
            encoded = {'current_requirement_id': row['id'], 'copy_fields': copied,
                       'literal_fields': {key: value for key, value in row.items() if key not in copied}}
            if len(canonical(encoded)) < len(canonical(row)):
                requirements[index] = encoded
                metadata['rejected_requirement_indices'].append(index)
    resolution = projected.get('analysis_resolution')
    resolutions = resolution.get('resolutions') if isinstance(resolution, dict) else None
    if include_trace_quotes and isinstance(resolutions, list):
        for ri, entry in enumerate(resolutions):
            targets = entry.get('targets') if isinstance(entry, dict) else None
            if not isinstance(targets, list):
                continue
            for ti, target in enumerate(targets):
                value = _target_value(target, current)
                if value is _MISSING or 'quote' not in target:
                    continue
                quote = _bytes(target['quote'])
                marker = {'copy_current_target': True}
                if quote is not None and quote == _bytes(value) and len(canonical(marker)) < len(quote):
                    target['quote'] = marker
                    metadata['trace_quote_paths'].append([ri, ti])
    if not metadata['rejected_requirement_indices'] and not metadata['trace_quote_paths']:
        return envelope
    projected[METADATA] = metadata
    return output if len(canonical(output)) < len(original) else envelope


def expand_repeated_context(envelope):
    """Exact reconstruction for verification; does not execute or accept anything."""
    output = copy.deepcopy(envelope)
    state = output.get('state', {})
    metadata = state.get(METADATA)
    if not isinstance(metadata, dict) or metadata.get('encoding') != ENCODING:
        return output
    current = _full_requirements(state)
    for index in metadata['rejected_requirement_indices']:
        rows = state['rejected_proposal']['parameters']['requirements']
        encoded = rows[index]
        if (set(encoded) != {'current_requirement_id', 'copy_fields', 'literal_fields'}
                or set(encoded['copy_fields']) & set(encoded['literal_fields'])):
            raise ValueError('projection_reference_contract')
        reference = current[encoded['current_requirement_id']]
        rows[index] = {key: copy.deepcopy(reference[key]) for key in encoded['copy_fields']}
        rows[index].update(encoded['literal_fields'])
    for ri, ti in metadata['trace_quote_paths']:
        target = state['analysis_resolution']['resolutions'][ri]['targets'][ti]
        value = _target_value(target, current)
        if value is _MISSING or target['quote'] != {'copy_current_target': True}:
            raise ValueError('projection_reference_contract')
        target['quote'] = copy.deepcopy(value)
    state.pop(METADATA)
    return output
