"""Versioned, lossless relation wire representation; no business inference."""
from collections import Counter
import copy
from dataclasses import replace
import json

from ada.adapters.catalog import canonical, digest
from ada.adapters import incremental_drafts, plan_link_patch

KEY = 'relation_representation'
VERSION = 'shared-context-fields-v1'
SELECTION_VERSION = 'shared-context-selections-v2'
SOURCE_EDGES_VERSION = 'shared-context-source-edges-v3'
INCREMENTAL_VERSIONS = (incremental_drafts.VERSION, plan_link_patch.REPRESENTATION)
SOURCE_ROLE_VERSIONS = (SOURCE_EDGES_VERSION, *INCREMENTAL_VERSIONS)
SELECTION_VERSIONS = (SELECTION_VERSION, *SOURCE_ROLE_VERSIONS)
VERSIONS = (VERSION, *SELECTION_VERSIONS)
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
SELECTION_FIELDS = {'source_ids': 'sources', 'clause_refs': 'clause_refs',
                    'requirement_anchors': 'anchors'}
SOURCE_EDGE_FIELDS = {
    'relation_plan': ('plan', 'operations', 'source_obligations', 'operation_ids'),
    'relation_critique': ('critique', 'findings', 'source_reviews', 'finding_ids'),
}


def enabled(state):
    if KEY not in state:
        return False
    if state[KEY] not in VERSIONS or state.get('relation_reasoning') != 'relation-reasoning-v3':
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


def selection_domains(envelope):
    """Complete frozen domains; lexical order is canonical, never a ranking."""
    from ada.domain.relation_contract_v2 import sources
    return {'source_ids': sorted(sources(envelope['specification'])),
            'clause_refs': sorted(c['id'] for c in envelope['specification']['clauses']),
            'requirement_anchors': sorted(r['id'] for r in envelope['state']['requirements'])}


def row_slots(envelope):
    state = envelope['state']
    if state['phase'] in {'relation_plan', 'relation_critique'}:
        key = 'source_obligations' if state['phase'] == 'relation_plan' else 'source_reviews'
        return {key: ('source_id', state['normal_source_ids'])}
    if state['phase'] == 'relation_repair':
        return {'dispositions': ('issue_id', [f['id'] for f in state['relation_critique']['findings']])}
    return {}


def selection_schema(schema, envelope):
    """Start after aliasing, so selected ID keys are never treated as fields."""
    domains = {SELECTION_FIELDS[k]: v for k, v in selection_domains(envelope).items()}
    def walk(node):
        result = copy.deepcopy(node)
        for key, child in result.get('properties', {}).items():
            if key in domains and child.get('type') == 'array':
                result['properties'][key] = {
                    'type': 'object', 'properties': {i: {'enum': [True]} for i in domains[key]},
                    'required': [], 'additionalProperties': False,
                    'minProperties': child.get('minItems', 0),
                    'maxProperties': min(child['maxItems'], len(domains[key]))}
            else:
                result['properties'][key] = walk(child)
        if isinstance(result.get('items'), dict):
            result['items'] = walk(result['items'])
        for key in ('anyOf', 'allOf', 'oneOf'):
            if key in result:
                result[key] = [walk(child) for child in result[key]]
        return result
    result = walk(schema)
    parameters = result['properties']['parameters']['properties']
    for key, (identity, slots) in row_slots(envelope).items():
        rows = parameters[ALIASES.get(key, key)]
        if rows['minItems'] != len(slots) or rows['maxItems'] != len(slots):
            raise ValueError('relation_selection_slot_count_changed')
        item = rows['items']; field = ALIASES.get(identity, identity)
        item['properties'].pop(field); item['required'].remove(field)
    if envelope['state'].get(KEY) in SOURCE_ROLE_VERSIONS:
        edge = SOURCE_EDGE_FIELDS.get(envelope['state']['phase'])
        if edge:
            container, members, rows, selected = edge
            member = parameters[container]['properties'][members]['items']
            for branch in member.get('anyOf', [member]):
                sources = branch['properties']['basis']['properties']['sources']['properties']
                for identifier in sources:
                    sources[identifier] = {'type': 'integer', 'enum': [0, 1]}
            item = parameters[ALIASES.get(rows, rows)]['items']
            field = ALIASES.get(selected, selected)
            item['properties'].pop(field); item['required'].remove(field)
    return result


def output_to_wire(value, envelope):
    """Explicit inverse for neutral software transports; never fixes bad output."""
    if envelope['state'].get(KEY) not in SELECTION_VERSIONS:
        return rename_fields(value)
    value = copy.deepcopy(value); domains = selection_domains(envelope)
    edge = (SOURCE_EDGE_FIELDS.get(envelope['state']['phase'])
            if envelope['state'].get(KEY) in SOURCE_ROLE_VERSIONS else None)
    roles = []
    if edge:
        container, members, rows, selected = edge
        items = value['parameters'][container][members]
        by_id = {item['id']: item for item in items}
        if len(by_id) != len(items):
            raise ValueError('relation_source_edge_duplicate_identity')
        choices = {identifier: set() for identifier in by_id}
        for row in value['parameters'][rows]:
            chosen = row[selected]
            if len(chosen) != len(set(chosen)) or not set(chosen) <= by_id.keys():
                raise ValueError('relation_source_edge_selection_invalid')
            for identifier in chosen:
                if row['source_id'] not in by_id[identifier]['basis']['source_ids']:
                    raise ValueError('relation_source_edge_basis_mismatch')
                choices[identifier].add(row['source_id'])
        roles = [{sid: int(sid in choices[item['id']]) for sid in item['basis']['source_ids']}
                 for item in items]
    for key, (identity, slots) in row_slots(envelope).items():
        rows = value['parameters'][key]
        indexed = {row[identity]: row for row in rows}
        if len(indexed) != len(rows) or set(indexed) != set(slots):
            raise ValueError('relation_selection_row_identity_invalid')
        value['parameters'][key] = [indexed[i] for i in slots]
        for row in value['parameters'][key]:
            row.pop(identity)
    def walk(node):
        if isinstance(node, list):
            return [walk(child) for child in node]
        if not isinstance(node, dict):
            return node
        result = {}
        for key, child in node.items():
            field = ALIASES.get(key, key)
            if key in domains:
                if (not isinstance(child, list) or not all(isinstance(i, str) for i in child)
                        or len(set(child)) != len(child) or not set(child) <= set(domains[key])):
                    raise ValueError('relation_selection_members_invalid')
                result[field] = {i: True for i in child}
            else:
                result[field] = walk(child)
        if len(result) != len(node):
            raise ValueError('relation_representation_alias_collision')
        return result
    result = walk(value)
    if envelope['state'][KEY] in INCREMENTAL_VERSIONS and envelope['state']['phase'] == 'relation_draft':
        incremental_drafts.encode(result['parameters'], envelope['state'])
    if edge:
        container, members, rows, selected = edge
        for item, sources in zip(result['parameters'][container][members], roles):
            item['basis']['sources'] = sources
        for row in result['parameters'][ALIASES.get(rows, rows)]:
            row.pop(ALIASES.get(selected, selected))
    return result


def output_from_wire(value, envelope):
    if envelope['state'].get(KEY) not in SELECTION_VERSIONS:
        return rename_fields(value, REVERSE)
    domains = selection_domains(envelope)
    edge = (SOURCE_EDGE_FIELDS.get(envelope['state']['phase'])
            if envelope['state'].get(KEY) in SOURCE_ROLE_VERSIONS else None)
    roles = []
    if edge:
        value = copy.deepcopy(value)
        container, members, rows, selected = edge
        for item in value['parameters'][container][members]:
            sources = item['basis']['sources']
            if (not isinstance(sources, dict)
                    or any(type(v) is not int or v not in (0, 1) for v in sources.values())):
                raise ValueError('relation_source_edge_role_invalid')
            roles.append(sources)
            item['basis']['sources'] = dict.fromkeys(sources, True)
    def walk(node):
        if isinstance(node, list):
            return [walk(child) for child in node]
        if not isinstance(node, dict):
            return node
        result = {}
        for key, child in node.items():
            field = REVERSE.get(key, key)
            if key in SELECTION_FIELDS.values():
                if (not isinstance(child, dict) or any(v is not True for v in child.values())
                        or not child.keys() <= set(domains[field])):
                    raise ValueError('relation_selection_members_invalid')
                result[field] = [i for i in domains[field] if i in child]
            else:
                result[field] = walk(child)
        if len(result) != len(node):
            raise ValueError('relation_representation_alias_collision')
        return result
    result = walk(value)
    if envelope['state'][KEY] in INCREMENTAL_VERSIONS and envelope['state']['phase'] == 'relation_draft':
        incremental_drafts.decode(result['parameters'], envelope['state'])
    for key, (identity, slots) in row_slots(envelope).items():
        rows = result['parameters'][key]
        if len(rows) != len(slots) or any(identity in row for row in rows):
            raise ValueError('relation_selection_slot_count_changed')
        for row, identifier in zip(rows, slots):
            row[identity] = identifier
    if edge:
        container, members, rows, selected = edge
        items = result['parameters'][container][members]
        if len({item['id'] for item in items}) != len(items):
            raise ValueError('relation_source_edge_duplicate_identity')
        for row in result['parameters'][rows]:
            if selected in row:
                raise ValueError('relation_source_edge_selection_not_model_filled')
            row[selected] = [item['id'] for item, sources in zip(items, roles)
                             if sources.get(row['source_id']) == 1]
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
    state = envelope['state']
    if state.get(KEY) in INCREMENTAL_VERSIONS and state['phase'] == 'relation_draft':
        selected['draft_submission'] = incremental_drafts.guidance(envelope)
    return dict(selected, contract=envelope['state']['relation_reasoning'],
                representation=envelope['state'].get(KEY, VERSION))


def metadata(content):
    return {'version': content['representation'], 'input_encoding': content['context_encoding'],
            'input_sha256': digest(content), 'aliases_sha256': digest(ALIASES)}


def project(payload, schema, envelope):
    content = input_content(envelope)
    payload['messages'][1]['content'] = canonical(content).decode()
    if content['representation'] in SOURCE_ROLE_VERSIONS:
        payload['messages'][0]['content'] += (
            '\nWire ' + content['representation'] + ': plain context is literal; shared context replaces exact repeats '
            'with {"$shared":index} into this request\'s shared array of literal, nonrecursive values. '
            'Output aliases (canonical:wire): ' + canonical(ALIASES).decode() +
            '\nWhere declared by the schema, sources/clause_refs/anchors select IDs as ID:true objects; '
            'omitted keys are unselected, decoded in lexical order. Preserve all other lists and complete '
            'business content. Encoding is not semantic acceptance.')
        edge = SOURCE_EDGE_FIELDS.get(envelope['state']['phase'])
        if edge:
            container, members, rows, selected = edge
            rows = ALIASES.get(rows, rows); selected = ALIASES.get(selected, selected)
            payload['messages'][0]['content'] += (
                f' Exception: in parameters.{container}.{members}[*].basis.sources use integer 0=basis only, '
                '1=basis AND selected by that source row. A present 0 remains a basis. '
                f'Omit parameters.{rows}[*].{selected}; the host derives these links from role 1 '
                f'in declaration order. parameters.{rows} rows follow normal_source_ids; omit their source field.')
            if envelope['state']['phase'] == 'relation_plan':
                payload['messages'][0]['content'] += ' Keep parameters.plan.relations[*].ops as required.'
        elif envelope['state']['phase'] == 'relation_repair':
            payload['messages'][0]['content'] += (
                ' parameters.dispositions rows follow the frozen findings; omit their issue_id field. '
                'Keep parameters.plan_updates.relations[*].ops as required.')
        schema = selection_schema(wire_schema(schema), envelope)
        if content['representation'] in INCREMENTAL_VERSIONS:
            phase = envelope['state']['phase']
            payload['messages'][0]['content'] += incremental_drafts.INSTRUCTIONS.get(phase, '')
            if phase == 'relation_draft':
                schema = incremental_drafts.schema(schema, envelope['state'])
        return schema, metadata(content)
    payload['messages'][0]['content'] += (
        '\nWire representation ' + content['representation'] + ': context_encoding=plain carries the complete context; '
        'context_encoding=shared replaces exact repeated JSON values with {"$shared":index}. '
        'Resolve each index from this request\'s shared array; entries are complete literal values, not recursive references. '
        'All source content and its authority are unchanged. Output uses these field aliases '
        '(canonical name -> wire name); follow the supplied schema, preserve every value and array order: '
        + canonical(ALIASES).decode())
    schema = wire_schema(schema)
    if content['representation'] == SELECTION_VERSION:
        schema = selection_schema(schema, envelope)
        payload['messages'][0]['content'] += (
            '\nIn sources, clause_refs and anchors, select IDs as object keys with value true; '
            'omit unselected IDs. All legal IDs are in the schema; never rename ID keys as fields. '
            'The host orders selected IDs lexically, without ranking them. Other lists keep their order. '
            'obligations/source_reviews rows follow normal_source_ids exactly; omit each source field. '
            'dispositions rows follow the frozen critique findings exactly; omit issue_id. '
            'Retain every row and its complete content. Fixed identity is not semantic acceptance.')
    return schema, metadata(content)


def check_binding(bound, envelope):
    active = enabled(envelope['state'])
    if active:
        if bound.get(KEY) != metadata(input_content(envelope)):
            raise ValueError('relation_representation_binding_mismatch')
    elif KEY in bound:
        raise ValueError('relation_representation_binding_mismatch')
    return active


def wire_diagnostics(result, receipt, binding, wire_value=None, *, envelope=None):
    """Undo grouping first, then map the same leaf to its public short key."""
    from ada.adapters.mapping_representation import wire_diagnostics as ungroup
    from ada.adapters.contract_repair import ContractError, ErrorReport, report_errors
    result = ungroup(result, receipt)
    selected_policy = json.loads(binding.fields_json).get(KEY)
    if selected_policy is None:
        return result
    original = result if isinstance(result, ErrorReport) else report_errors(result)
    errors = []
    for error in original.errors:
        path = tuple(ALIASES.get(p, p) for p in error.path)
        if (envelope is not None and selected_policy['version'] in SOURCE_ROLE_VERSIONS
                and envelope['state']['phase'] == 'relation_plan' and not original.truncated
                and error.rule == 'normal_source_obligation_required'
                and path == ('parameters', 'obligations')):
            from ada.adapters.contract_repair import RepairTarget
            pars = wire_value['parameters']
            ops = pars['plan']['operations']
            for i, (source, row) in enumerate(zip(envelope['state']['normal_source_ids'],
                                                  pars['obligations'], strict=True)):
                if row['applicability'] != 'applies':
                    continue
                row_path = path + (i,)
                if not any(row[k] for k in ('available', 'required', 'outputs')):
                    errors.append(ContractError(row_path, 'missing_obligation_content',
                        f'{source}: missing facts or outputs; business content cannot be repaired.', 'global'))
                if not any(op['basis']['sources'].get(source) == 1 for op in ops):
                    coverage = [j for j, op in enumerate(ops) if source in op['clause_refs']]
                    basis = [j for j, op in enumerate(ops) if source in op['basis']['sources']]
                    errors.append(ContractError(row_path, 'missing_selected_operation',
                        f'{source}: no selected operation. Coverage indices={coverage}; basis indices={basis}.',
                        'reference', RepairTarget(row_path, 'select_operation_source', (source,))))
            continue
        if (selected_policy['version'] in INCREMENTAL_VERSIONS and envelope is not None
                and envelope['state']['phase'] == 'relation_draft' and path[:2] == ('parameters', 'requirements')):
            if len(path) > 3 and path[3] in incremental_drafts.OWNED:
                errors.append(ContractError(path[:1] + (incremental_drafts.NEW_ROWS,) + path[2:3],
                    'host_assigned_draft_identity', 'Draft identity and scope are fixed by the request.', 'global'))
                continue
            path = path[:1] + (incremental_drafts.NEW_ROWS,) + path[2:]
        target = replace(error.target, path=path) if error.target is not None else None
        if selected_policy['version'] in SELECTION_VERSIONS:
            if (selected_policy['version'] in SOURCE_ROLE_VERSIONS and len(error.path) >= 4
                    and error.path[0] == 'parameters' and (error.path[1], error.path[3]) in {
                        ('source_obligations', 'operation_ids'), ('source_reviews', 'finding_ids')}):
                errors.append(ContractError(path[:3], 'derived_source_link_host_mismatch',
                    'Source links are derived from roles; no automatic change to a role is authorized.', 'global'))
                continue
            if (len(error.path) == 4 and error.path[0] == 'parameters'
                    and (error.path[1], error.path[3]) in {
                        ('source_obligations', 'source_id'), ('source_reviews', 'source_id'),
                        ('dispositions', 'issue_id')}):
                errors.append(ContractError(path[:-1], 'fixed_row_identity_error',
                    'This row identity is frozen by the request and cannot be edited.', 'global'))
                continue
            for i, part in enumerate(error.path[:-1]):
                if part in SELECTION_FIELDS and type(error.path[i + 1]) is int:
                    try:
                        selected = wire_value
                        for key in path[:i + 1]:
                            selected = selected[key]
                        identifier = sorted(selected)[error.path[i + 1]]
                    except (TypeError, KeyError, IndexError):
                        path = ()
                    else:
                        path = path[:i + 1] + (identifier,) + path[i + 2:]
                    errors.append(ContractError(path, 'selected_reference_host_mismatch',
                        'The selected key already passed its frozen domain; no change to a valid key is authorized.', 'global'))
                    break
            else:
                errors.append(replace(error, path=path, target=target))
            continue
        errors.append(replace(error, path=path, target=target))
    mapped = report_errors(errors, skipped_checks=original.skipped_checks)
    if original.truncated:
        feedback = json.loads(mapped.feedback_json)
        feedback.update(truncated=True, total_errors=max(original.total_errors, mapped.total_errors))
        mapped = replace(mapped, truncated=True, total_errors=feedback['total_errors'],
                         feedback_json=canonical(feedback).decode())
    return mapped
