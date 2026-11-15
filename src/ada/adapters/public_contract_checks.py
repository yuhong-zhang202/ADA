"""Public thin-wire diagnostics, without a provider or JSON Schema dependency.

This intentionally small, fail-closed schema interpreter is not a general JSON
Schema implementation. Supported generation constraints are checked together;
complete host business/reference validation remains mandatory after a repair.
Only pure host callbacks belong here: no tools, state commits or model calls.
"""
from __future__ import annotations

import copy
import json
import math

from ada.adapters.contract_repair import (
    ContractError, ErrorReport, RepairTarget, report_errors,
)


_ANNOTATIONS = {'title', 'description', '$comment', 'default', 'examples'}
_KEYWORDS = {'type', 'enum', 'const', 'anyOf', 'properties', 'required',
             'additionalProperties', 'items', 'minItems', 'maxItems',
             'minLength', 'maxLength', 'minimum', 'maximum', 'uniqueItems',
             'minProperties', 'maxProperties'} | _ANNOTATIONS
_TYPES = {'object', 'array', 'string', 'integer', 'number', 'boolean', 'null'}
_REFERENCES = {'source_ids', 'clause_refs', 'operation_ids', 'requirement_id',
               'item_id', 'issue_id', 'dependencies', 'evidence_ids'}
# A bare index range (e.g. 0..19) is not the complete domain of a particular
# requirement/field. Do not turn it into a correction menu without host context.


class _UnsupportedSchema(ValueError):
    pass


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _json_value(value):
    if value is None or type(value) in (str, int, bool):
        return
    if type(value) is float and math.isfinite(value):
        return
    if isinstance(value, list):
        for item in value:
            _json_value(item)
        return
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        for item in value.values():
            _json_value(item)
        return
    raise ValueError


def _same(left, right):
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same(left[k], right[k]) for k in left)
    return left == right


def _is_type(value, kind):
    return {
        'object': lambda: isinstance(value, dict),
        'array': lambda: isinstance(value, list),
        'string': lambda: isinstance(value, str),
        'integer': lambda: type(value) is int,
        'number': lambda: type(value) in (int, float),
        'boolean': lambda: type(value) is bool,
        'null': lambda: value is None,
    }[kind]()


def _schema(schema):
    if type(schema) is bool:
        return
    if not isinstance(schema, dict) or set(schema) - _KEYWORDS:
        raise _UnsupportedSchema
    if 'type' in schema:
        types = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
        if not types or any(not isinstance(kind, str) or kind not in _TYPES for kind in types) or len(set(types)) != len(types):
            raise _UnsupportedSchema
    if 'enum' in schema and not isinstance(schema['enum'], list):
        raise _UnsupportedSchema
    if 'properties' in schema:
        if not isinstance(schema['properties'], dict) or any(not isinstance(key, str) for key in schema['properties']):
            raise _UnsupportedSchema
        for child in schema['properties'].values():
            _schema(child)
    if 'required' in schema:
        required = schema['required']
        if not isinstance(required, list) or any(not isinstance(key, str) for key in required) or len(set(required)) != len(required):
            raise _UnsupportedSchema
    for key in ('items', 'additionalProperties'):
        if key in schema:
            _schema(schema[key])
    if 'anyOf' in schema:
        branches = schema['anyOf']
        if not isinstance(branches, list) or not branches:
            raise _UnsupportedSchema
        for branch in branches:
            _schema(branch)
    for key in ('minItems', 'maxItems', 'minLength', 'maxLength', 'minProperties', 'maxProperties'):
        if key in schema and (type(schema[key]) is not int or schema[key] < 0):
            raise _UnsupportedSchema
    for key in ('minimum', 'maximum'):
        if key in schema and (type(schema[key]) not in (int, float) or not math.isfinite(schema[key])):
            raise _UnsupportedSchema
    if 'uniqueItems' in schema and type(schema['uniqueItems']) is not bool:
        raise _UnsupportedSchema
    _encoded(schema)


def _error(path, code, rule, category='structure', target=None, skip=False):
    return ContractError(path, code, rule, category, target, skip)


def _reference_target(path, schema, value, reference_fields=_REFERENCES):
    field = path[-2] if len(path) > 1 and type(path[-1]) is int else path[-1] if path else None
    if field not in reference_fields or value is not None and type(value) not in (str, int, float, bool):
        return None
    values = schema.get('enum', [schema['const']] if 'const' in schema else [])
    if not values or any(item is not None and type(item) not in (str, int) for item in values):
        return None
    # A schema can combine enum with other bounds. Every offered ID must satisfy
    # the complete local schema, not merely one clause of the generation schema.
    if any(_walk(item, schema, path, repairs=False) for item in values):
        return None
    unique = []
    for item in values:
        if not any(_same(item, existing) for existing in unique):
            unique.append(item)
    return RepairTarget(path, 'reference', tuple(unique)) if path else None


def _mechanical_target(value, schema, path):
    if not path:
        return None
    if not isinstance(value, list) and not _walk([value], schema, path, repairs=False):
        return RepairTarget(path, 'wrap_singleton')
    if isinstance(value, list) and len(value) == 1 and not _walk(value[0], schema, path, repairs=False):
        return RepairTarget(path, 'unwrap_singleton')
    return None


def _choices(schema):
    if not isinstance(schema, dict):
        return None
    if 'const' in schema:
        return [schema['const']]
    return schema.get('enum')


def _unique_branch(value, branches):
    """Use an already supplied discriminator; never choose a missing answer."""
    identified = set()
    typed = []
    for index, branch in enumerate(branches):
        if not isinstance(branch, dict) or 'type' not in branch:
            typed = []
            break
        kinds = branch['type'] if isinstance(branch['type'], list) else [branch['type']]
        if any(_is_type(value, kind) for kind in kinds):
            typed.append(index)
    if len(typed) == 1:
        identified.add(typed[0])
    if isinstance(value, dict) and all(isinstance(branch, dict) for branch in branches):
        common = set.intersection(*(set(branch.get('properties', {})) for branch in branches))
        for key in sorted(common & value.keys()):
            choices = [_choices(branch['properties'][key]) for branch in branches]
            if any(domain is None for domain in choices):
                continue
            matches = [index for index, domain in enumerate(choices)
                       if any(_same(value[key], item) for item in domain)]
            if len(matches) == 1:
                identified.add(matches[0])
    return next(iter(identified)) if len(identified) == 1 else None


def _walk(value, schema, path=(), *, repairs=True, reference_fields=_REFERENCES, set_fields=(), source_roles=False):
    if schema is True:
        return []
    if schema is False:
        return [_error(path, 'value_forbidden', 'This position is forbidden by the public schema.')]
    errors = []
    if 'anyOf' in schema:
        branches = schema['anyOf']
        inspected = [_walk(value, branch, path, repairs=repairs, reference_fields=reference_fields,
                           set_fields=set_fields, source_roles=source_roles) for branch in branches]
        if not any(not result for result in inspected):
            selected = _unique_branch(value, branches)
            if selected is None:
                errors.append(_error(path, 'ambiguous_schema_branch',
                    'The submitted discriminator does not identify one admissible schema branch; dependent checks were not selected.', skip=True))
            else:
                errors.extend(inspected[selected])
        # anyOf can coexist with ordinary constraints; both apply.
    kinds = schema.get('type')
    kinds = kinds if isinstance(kinds, list) else [kinds] if kinds else []
    if kinds and not any(_is_type(value, kind) for kind in kinds):
        target = _reference_target(path, schema, value, reference_fields) if repairs else None
        target = target or (_mechanical_target(value, schema, path) if repairs else None)
        errors.append(_error(path, 'type_mismatch', 'Expected public type: ' + ', '.join(kinds) + '.',
                             'reference' if target and target.mode == 'reference' else 'type', target, True))
        return errors
    for keyword in ('enum', 'const'):
        if keyword not in schema:
            continue
        choices = schema[keyword] if keyword == 'enum' else [schema[keyword]]
        if not any(_same(value, item) for item in choices):
            target = _reference_target(path, schema, value, reference_fields) if repairs else None
            target = target or (_mechanical_target(value, schema, path) if repairs else None)
            errors.append(_error(path, 'public_' + keyword + '_mismatch',
                'Value must match the public ' + keyword + ' constraint.',
                'reference' if target and target.mode == 'reference' else 'structure', target))
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        selection = (bool(path) and path[-1] in set_fields and schema.get('type') == 'object'
                     and schema.get('additionalProperties') is False
                     and all(_same(child, {'enum': [True]}) for child in properties.values()))
        role_selection = (source_roles and len(path) == 6 and path[0] == 'parameters'
                          and (path[1], path[2]) in {('plan', 'operations'), ('critique', 'findings')}
                          and type(path[3]) is int and path[4:] == ('basis', 'sources')
                          and schema.get('type') == 'object' and schema.get('additionalProperties') is False
                          and all(_same(child, {'type': 'integer', 'enum': [0, 1]}) for child in properties.values()))
        available = tuple(key for key in properties if key not in value) if selection or role_selection else ()
        unknown_count = len(value.keys() - properties.keys())
        for missing in sorted(set(schema.get('required', [])) - value.keys()):
            errors.append(_error(path + (missing,), 'required_field_missing',
                                 'The public schema requires this field; no business value is supplied by the host.', skip=True))
        additional = schema.get('additionalProperties', True)
        for name in sorted(value):
            if name in properties:
                errors.extend(_walk(value[name], properties[name], path + (name,), repairs=repairs and not role_selection,
                                    reference_fields=reference_fields, set_fields=set_fields, source_roles=source_roles))
            elif additional is False:
                if selection and repairs and value[name] is True and unknown_count <= len(available):
                    errors.append(_error(path + (name,), 'unknown_reference_key',
                        'Replace only this unknown key with an unused ID from the complete frozen domain; retain true and all other content.',
                        'reference', RepairTarget(path + (name,), 'reference_key', available)))
                elif (role_selection and repairs and type(value[name]) is int and value[name] in (0, 1)
                      and unknown_count <= len(available)):
                    errors.append(_error(path + (name,), 'unknown_source_role_key',
                        'Rename only this unknown source key within the complete unused domain, retaining its integer role and all other content.',
                        'reference', RepairTarget(path + (name,), 'source_role_key', available)))
                else:
                    errors.append(_error(path + (name,), 'unexpected_field', 'The public schema does not allow this field.'))
            elif isinstance(additional, dict):
                errors.extend(_walk(value[name], additional, path + (name,), repairs=repairs,
                                    reference_fields=reference_fields, set_fields=set_fields, source_roles=source_roles))
        for key, failed in [('minProperties', len(value) < schema.get('minProperties', 0)),
                            ('maxProperties', len(value) > schema.get('maxProperties', math.inf))]:
            if failed:
                errors.append(_error(path, key + '_violated', f'Object property count must satisfy {key}={schema[key]}.'))
    elif isinstance(value, list):
        for key, failed in [('minItems', len(value) < schema.get('minItems', 0)),
                            ('maxItems', len(value) > schema.get('maxItems', math.inf))]:
            if failed:
                errors.append(_error(path, key + '_violated', f'Array length must satisfy {key}={schema[key]}.'))
        if schema.get('uniqueItems') and any(_same(item, earlier) for index, item in enumerate(value) for earlier in value[:index]):
            errors.append(_error(path, 'duplicate_array_item', 'Array items must be unique; do not silently delete original values.'))
        for index, item in enumerate(value):
            errors.extend(_walk(item, schema.get('items', {}), path + (index,), repairs=repairs,
                                reference_fields=reference_fields, set_fields=set_fields, source_roles=source_roles))
    elif isinstance(value, str):
        for key, failed in [('minLength', len(value) < schema.get('minLength', 0)),
                            ('maxLength', len(value) > schema.get('maxLength', math.inf))]:
            if failed:
                errors.append(_error(path, key + '_violated', f'String length must satisfy {key}={schema[key]}.'))
    elif type(value) in (int, float):
        for key, failed in [('minimum', value < schema.get('minimum', -math.inf)),
                            ('maximum', value > schema.get('maximum', math.inf))]:
            if failed:
                errors.append(_error(path, key + '_violated', f'Number must satisfy {key}={schema[key]}; a generic bound does not identify a valid business reference.'))
    return errors


def diagnose(wire_value, thin_schema, *, host_validate=None, reference_policy='content-references-v1',
             representation=None):
    """Return all safely checkable public errors, with conservative repair masks.

    Structural errors defer the complete host callback with an explicit skip;
    a corrected candidate must pass this function again with that callback.
    A callback must return structured errors/ErrorReport, never an action/tool
    result. Unknown exceptions are nonrepairable and their details are withheld.
    """
    try:
        _json_value(thin_schema)
        _json_value(wire_value)
        _schema(thin_schema)
        _encoded(wire_value)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return report_errors([_error((), 'unsupported_public_schema_or_json',
            'The public schema or JSON value cannot be checked completely by this diagnostic version.', 'global')])
    from ada.domain.reference_policy import ANCHORED, validate_policy
    selected=validate_policy(reference_policy)
    fields=_REFERENCES | {'requirement_anchors'} if selected==ANCHORED else _REFERENCES
    set_fields = ()
    source_roles = False
    if representation is not None:
        from ada.adapters.relation_representation import VERSIONS, SELECTION_VERSIONS, SOURCE_EDGES_VERSION, SELECTION_FIELDS, ALIASES
        if representation not in VERSIONS:
            raise ValueError('relation_representation_policy_invalid')
        fields = {ALIASES.get(name, name) for name in fields}
        if representation in SELECTION_VERSIONS:
            set_fields = SELECTION_FIELDS.values()
        source_roles = representation == SOURCE_EDGES_VERSION
    errors = _walk(wire_value, thin_schema, reference_fields=fields, set_fields=set_fields, source_roles=source_roles)
    if errors:
        return report_errors(errors, skipped_checks=('complete_host_validation:public_contract_errors',) if host_validate else ())
    if host_validate is None:
        return report_errors([])
    try:
        result = host_validate(copy.deepcopy(wire_value))
        report = result if isinstance(result, ErrorReport) else report_errors(result)
        # Rebuild public diagnostics so forged counters/feedback do not hide an
        # error even when a caller accidentally returns an inconsistent report.
        if not report.truncated and report != report_errors(report.errors, skipped_checks=report.skipped_checks):
            raise ValueError
        return report
    except Exception:
        return report_errors([_error((), 'unlocatable_host_validation_failure',
            'A complete host check failed without safe public field diagnostics.', 'global')])
