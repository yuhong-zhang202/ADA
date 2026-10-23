"""Lossless references for repeated context, never executable model actions."""
import copy

from ada.adapters.catalog import canonical, digest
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
    'Apply the same reconstruction at each observation_requirement_path within observations. '
    'Fields absent from both stay absent; do not fill missing fields. '
    'At each marked trace quote path [resolution index,target index], copy the exact current field '
    'selected by that target: null index means the whole field, integer index means that list item. '
    'Preserve value types and list order. Unmarked entries and stale quotes remain literal. '
    'Return the original action contract, never this projection encoding.')
_MISSING = object()


def rejected_candidate_access(action, requirements):
    """Describe a fully retained candidate reachable through read_requirement.

    Unsupported/malformed outer shapes stay literal, rather than hiding fields
    that the existing read tool could not retrieve. Inner malformed notes and
    trace entries are retained verbatim in the first page.
    """
    if (not isinstance(action, dict) or set(action) != {'tool', 'parameters', 'reason', 'evidence_ids'}
            or action['tool'] not in {'refine_requirements', 'review_requirements'}):
        return None
    parameters = action['parameters']
    names = ('requirements', 'condition_reviews', 'resolutions', 'exclusions')
    if not isinstance(parameters, dict) or set(parameters) != set(names):
        return None
    if any(not isinstance(parameters[name], list) for name in names):
        return None
    known = {row['id'] for row in requirements if isinstance(row, dict) and isinstance(row.get('id'), str)}
    rows = parameters['requirements']
    ids = [row.get('id') if isinstance(row, dict) else None for row in rows]
    if not ids or any(not isinstance(rid, str) or rid not in known for rid in ids) or len(set(ids)) != len(ids):
        return None
    # Include existing requirements referenced only by a trace or a note, so
    # every original list entry remains retrievable without a new tool.
    for name in ('condition_reviews', 'resolutions'):
        for item in parameters[name]:
            refs = [item.get('requirement_id')] if isinstance(item, dict) else []
            if name == 'resolutions' and isinstance(item, dict) and isinstance(item.get('targets'), list):
                refs += [t.get('requirement_id') for t in item['targets'] if isinstance(t, dict)]
            ids += [rid for rid in refs if isinstance(rid, str) and rid in known and rid not in ids]
    return {'candidate_id': 'rejected:' + digest(action), 'candidate_sha256': digest(action),
            'tool': action['tool'], 'accepted': False, 'requirement_ids': ids,
            'list_counts': {name: len(parameters[name]) for name in names},
            'access': 'read_requirement(requirement_id) returns the accepted definition and a separately labelled rejected_candidate page. '
                      'Read every listed id to recover the entire original candidate; indexed entries preserve order and duplicates. '
                      'The first id also returns the action header, unassigned entries and exclusions. The candidate is not executed or accepted.'}


def rejected_candidate_page(action, requirements, requirement_id):
    """Read-only, indexed fragments; never repair or accept the candidate."""
    access = rejected_candidate_access(action, requirements)
    if not access or requirement_id not in access['requirement_ids']:
        return None
    first = access['requirement_ids'][0]
    known = set(access['requirement_ids'])
    def owners(name, item):
        if not isinstance(item, dict):
            return {first}
        ids = [item.get('id')] if name == 'requirements' else [item.get('requirement_id')]
        if name == 'resolutions' and isinstance(item.get('targets'), list):
            ids += [t.get('requirement_id') for t in item['targets'] if isinstance(t, dict)]
        return {rid for rid in ids if isinstance(rid, str) and rid in known} or {first}
    page = {'candidate_id': access['candidate_id'], 'candidate_sha256': access['candidate_sha256'],
            'accepted': False, 'requirement_id': requirement_id,
            'parameters': {name: [{'index': index, 'value': copy.deepcopy(item)}
                                  for index, item in enumerate(values)
                                  if requirement_id in (owners(name, item) if name != 'exclusions' else {first})]
                           for name, values in action['parameters'].items()}}
    if requirement_id == first:
        page['action_header'] = {k: copy.deepcopy(v) for k, v in action.items() if k != 'parameters'}
    return page


def summarize_rejected_candidate(envelope):
    """Last-resort explicit paging only when earlier lossless projection fails."""
    state = envelope.get('state', {})
    access = state.get('rejected_proposal_access')
    if not isinstance(access, dict) or not access.get('candidate_id') or not state.get('rejected_proposal'):
        return envelope
    output = copy.deepcopy(envelope)
    projected = output['state']
    projected['rejected_proposal'] = dict(access, projection_only=True, full_candidate_in_checkpoint=True)
    projected.pop('rejected_proposal_access', None)  # Same index is now inline above.
    # Earlier lossless references pointed into the replaced literal candidate.
    # Current trace references remain valid and their expansion is unchanged.
    if METADATA in projected:
        projected[METADATA]['rejected_requirement_indices'] = []
    return output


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
                'trace_quote_paths': [], 'observation_requirement_paths': [], 'instruction': INSTRUCTION}
    def encode_requirement(row):
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            return row
        reference = current.get(row['id'])
        if reference is None:
            return row
        copied = sorted(key for key, value in row.items() if isinstance(key, str)
                        and key in reference and _bytes(value) == _bytes(reference[key])
                        and _bytes(value) is not None)
        if not copied:
            return row
        encoded = {'current_requirement_id': row['id'], 'copy_fields': copied,
                   'literal_fields': {key: value for key, value in row.items() if key not in copied}}
        return encoded if len(canonical(encoded)) < len(canonical(row)) else row
    rejected = projected.get('rejected_proposal')
    parameters = rejected.get('parameters') if isinstance(rejected, dict) else None
    requirements = parameters.get('requirements') if isinstance(parameters, dict) else None
    if isinstance(requirements, list):
        for index, row in enumerate(requirements):
            encoded = encode_requirement(row)
            if encoded is not row:
                requirements[index] = encoded
                metadata['rejected_requirement_indices'].append(index)
    for oi, evidence in enumerate(output.get('observations', [])):
        if evidence.get('tool') != 'read_requirement':
            continue
        observation = evidence.get('observation', {})
        paths = [['observation', 'requirement']]
        page = observation.get('rejected_candidate', {})
        entries = page.get('parameters', {}).get('requirements', [])
        paths += [['observation', 'rejected_candidate', 'parameters', 'requirements', i, 'value']
                  for i, entry in enumerate(entries) if isinstance(entry, dict) and 'value' in entry]
        for path in paths:
            parent = evidence
            for part in path[:-1]:
                parent = parent[part]
            row = parent.get(path[-1])
            encoded = encode_requirement(row)
            if encoded is not row:
                parent[path[-1]] = encoded
                metadata['observation_requirement_paths'].append([oi, *path])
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
    if not any(metadata[name] for name in ('rejected_requirement_indices', 'trace_quote_paths', 'observation_requirement_paths')):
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
    for path in metadata.get('observation_requirement_paths', []):
        parent = output['observations']
        for part in path[:-1]:
            parent = parent[part]
        encoded = parent[path[-1]]
        if (set(encoded) != {'current_requirement_id', 'copy_fields', 'literal_fields'}
                or set(encoded['copy_fields']) & set(encoded['literal_fields'])):
            raise ValueError('projection_reference_contract')
        reference = current[encoded['current_requirement_id']]
        parent[path[-1]] = {key: copy.deepcopy(reference[key]) for key in encoded['copy_fields']}
        parent[path[-1]].update(encoded['literal_fields'])
    for ri, ti in metadata['trace_quote_paths']:
        target = state['analysis_resolution']['resolutions'][ri]['targets'][ti]
        value = _target_value(target, current)
        if value is _MISSING or target['quote'] != {'copy_current_target': True}:
            raise ValueError('projection_reference_contract')
        target['quote'] = copy.deepcopy(value)
    state.pop(METADATA)
    return output
