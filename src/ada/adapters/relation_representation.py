"""Versioned, lossless relation wire representation; no business inference."""
from collections import Counter
import copy
from dataclasses import replace
import json

from ada.adapters.catalog import canonical, digest

KEY = 'relation_representation'
VERSION = 'shared-context-fields-v1'
ALIASES = {
    'trigger_alternatives_unknowns': 'conditions', 'object_unit_scope': 'scope',
    'time_perspective': 'time', 'operation_ids': 'ops', 'source_ids': 'sources',
    'computed_outputs': 'outputs', 'input_facts': 'inputs',
    'source_obligations': 'obligations', 'available_facts': 'available',
    'required_facts': 'required', 'source_id': 'source',
    'requirement_targets': 'req_targets', 'requirement_anchors': 'anchors',
    'requirement_id': 'requirement', 'missing_or_unsupported': 'gap',
    'admissible_situation': 'situation', 'affected_scope': 'affected',
}
REVERSE = {v: k for k, v in ALIASES.items()}


def enabled(state):
    if KEY not in state:
        return False
    if state[KEY] != VERSION or state.get('relation_reasoning') != 'relation-reasoning-v3':
        raise ValueError('relation_representation_policy_invalid')
    return True


def validate_manifest(manifest):
    if enabled(manifest) and manifest.get('normal_source_review') != 'normal-source-review-v1':
        raise ValueError('relation_representation_requires_source_review')


def rename_fields(value, names=ALIASES):
    """Only object keys change. String values and array order are untouched."""
    if isinstance(value, dict):
        renamed = {names.get(k, k): rename_fields(v, names) for k, v in value.items()}
        if len(renamed) != len(value):
            raise ValueError('relation_representation_alias_collision')
        return renamed
    if isinstance(value, list):
        return [rename_fields(v, names) for v in value]
    return value


def wire_schema(schema):
    """Rename property declarations, never schema keywords or enum values."""
    result = copy.deepcopy(schema)
    if 'properties' in result:
        props = result['properties']
        result['properties'] = {ALIASES.get(k, k): wire_schema(v) for k, v in props.items()}
        if len(result['properties']) != len(props):
            raise ValueError('relation_representation_alias_collision')
    if 'required' in result:
        result['required'] = [ALIASES.get(k, k) for k in result['required']]
    for key in ('items', 'additionalProperties'):
        if isinstance(result.get(key), dict):
            result[key] = wire_schema(result[key])
    for key in ('anyOf', 'allOf', 'oneOf'):
        if key in result:
            result[key] = [wire_schema(v) for v in result[key]]
    return result


def shared_context(value):
    counts = Counter()
    def scan(v):
        if isinstance(v, (dict, list, str)) and len(canonical(v)) >= 48:
            counts[canonical(v)] += 1
        if isinstance(v, dict):
            if set(v) == {'$shared'}:
                raise ValueError('relation_representation_marker_collision')
            for child in v.values():
                scan(child)
        elif isinstance(v, list):
            for child in v:
                scan(child)
    scan(value)
    indices, table = {}, []
    def pack(v):
        key = canonical(v) if isinstance(v, (dict, list, str)) else None
        if counts.get(key, 0) > 1:
            if key not in indices:
                indices[key] = len(table)
                table.append(copy.deepcopy(v))
            return {'$shared': indices[key]}
        if isinstance(v, dict):
            # SQLite JSON reload may reorder object keys. Reference allocation
            # must depend on canonical content, never construction order.
            return {k: pack(v[k]) for k in sorted(v)}
        if isinstance(v, list):
            return [pack(x) for x in v]
        return v
    return {'context': pack(value), 'shared': table, 'context_encoding': 'shared'}


def restore_context(content):
    if content['context_encoding'] == 'plain':
        return copy.deepcopy(content['context'])
    if content['context_encoding'] != 'shared' or not isinstance(content['shared'], list):
        raise ValueError('relation_representation_encoding_invalid')
    def restore(v):
        if isinstance(v, dict):
            if set(v) == {'$shared'}:
                index = v['$shared']
                if type(index) is not int or not 0 <= index < len(content['shared']):
                    raise ValueError('relation_representation_reference_invalid')
                # Table entries are literal JSON, not recursively interpreted references.
                return copy.deepcopy(content['shared'][index])
            return {k: restore(x) for k, x in v.items()}
        if isinstance(v, list):
            return [restore(x) for x in v]
        return v
    return restore(content['context'])


def input_content(envelope):
    plain = {'context': envelope, 'context_encoding': 'plain'}
    try:
        shared = shared_context(envelope)
    except ValueError as exc:
        if str(exc) != 'relation_representation_marker_collision':
            raise
        shared = plain
    if restore_context(shared) != envelope:
        raise ValueError('relation_representation_roundtrip')
    # Compare both wire bytes (outer JSON escaping) and conservative input size.
    def sizes(v):
        text = canonical(v).decode()
        return len(json.dumps(text).encode()), len(text.encode())
    a, b = sizes(shared), sizes(plain)
    selected = shared if a[0] < b[0] and a[1] < b[1] else plain
    return dict(selected, contract=envelope['state']['relation_reasoning'], representation=VERSION)


def metadata(content):
    return {'version': VERSION, 'input_encoding': content['context_encoding'],
            'input_sha256': digest(content), 'aliases_sha256': digest(ALIASES)}


def project(payload, schema, envelope):
    content = input_content(envelope)
    payload['messages'][1]['content'] = canonical(content).decode()
    payload['messages'][0]['content'] += (
        '\nWire representation shared-context-fields-v1: context_encoding=plain carries the complete context; '
        'context_encoding=shared replaces exact repeated JSON values with {"$shared":index}. '
        'Resolve each index from this request\'s shared array; entries are complete literal values, not recursive references. '
        'All source content and its authority are unchanged. Output uses these field aliases '
        '(canonical name -> wire name); follow the supplied schema, preserve every value and array order: '
        + canonical(ALIASES).decode())
    return wire_schema(schema), metadata(content)


def check_binding(bound, envelope):
    active = enabled(envelope['state'])
    if active:
        if bound.get(KEY) != metadata(input_content(envelope)):
            raise ValueError('relation_representation_binding_mismatch')
    elif KEY in bound:
        raise ValueError('relation_representation_binding_mismatch')
    return active


def wire_diagnostics(result, receipt, binding):
    """Undo grouping first, then map the same leaf to its public short key."""
    from ada.adapters.mapping_representation import wire_diagnostics as ungroup
    from ada.adapters.contract_repair import ErrorReport, report_errors
    result = ungroup(result, receipt)
    if KEY not in json.loads(binding.fields_json):
        return result
    original = result if isinstance(result, ErrorReport) else report_errors(result)
    errors = []
    for error in original.errors:
        path = tuple(ALIASES.get(p, p) for p in error.path)
        target = replace(error.target, path=path) if error.target is not None else None
        errors.append(replace(error, path=path, target=target))
    mapped = report_errors(errors, skipped_checks=original.skipped_checks)
    if original.truncated:
        feedback = json.loads(mapped.feedback_json)
        feedback.update(truncated=True, total_errors=max(original.total_errors, mapped.total_errors))
        mapped = replace(mapped, truncated=True, total_errors=feedback['total_errors'],
                         feedback_json=canonical(feedback).decode())
    return mapped
