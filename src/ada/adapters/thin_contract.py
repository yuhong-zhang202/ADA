"""Optional provider projection; never replaces authoritative action validation.

Keep the wire response in the ledger unchanged. ``expand`` returns a separate
host interpretation. Callers must live-check source/knowledge authority before
both functions and persist bindings by request ID for replay/idempotency.
"""
import copy
from dataclasses import dataclass
import json

from ada.adapters.catalog import canonical, digest
from ada.domain.contracts import Action
from ada.domain.action_audit import LEGACY, validate_policy
from ada.domain.mapping_representation import STRICT, normalize, validate_policy as validate_mapping_policy
from ada.domain.reference_policy import LEGACY as LEGACY_REFERENCE, validate_policy as validate_reference_policy

VERSION = 'thin-contract-v1'
HASH_FIELDS = ('requirements_sha256', 'plan_sha256', 'critique_sha256', 'staged_sha256')
_REMOVED = {'pattern', 'allOf', 'if', 'then', 'else', 'not', 'oneOf'}


@dataclass(frozen=True)
class Binding:
    version: str
    request_id: str
    envelope_sha256: str
    original_payload_sha256: str
    wire_payload_sha256: str
    schema_json: str
    fields_json: str


def _relax(schema):
    """Drop generation-only refinements; keep shape, choices and text intact."""
    if not isinstance(schema, dict):
        return copy.deepcopy(schema)
    result = {}
    for key, value in schema.items():
        if key in _REMOVED:
            continue
        if key == 'properties':
            result[key] = {name: _relax(child) for name, child in value.items()}
        elif key in {'items', 'additionalProperties'} and isinstance(value, dict):
            result[key] = _relax(value)
        elif key == 'anyOf':
            result[key] = [_relax(child) for child in value]
        else:
            result[key] = copy.deepcopy(value)
    return result


def _action_schema(schema):
    """Preserve dynamic tool parameter alternatives without conditional schemas."""
    branches = schema.get('allOf')
    if not branches:
        return _relax(schema)
    alternatives = []
    tools = schema['properties']['tool'].get('enum', [])
    for branch in branches:
        try:
            tool = branch['if']['properties']['tool']['const']
            parameters = branch['then']['properties']['parameters']
            if set(branch) != {'if', 'then'} or tool not in tools:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ValueError('thin_dynamic_contract_unsupported') from None
        candidate = _relax(schema)
        candidate['properties']['tool'] = {'enum': [tool]}
        candidate['properties']['parameters'] = _relax(parameters)
        alternatives.append(candidate)
    if len(alternatives) != len(tools) or {x['properties']['tool']['enum'][0] for x in alternatives} != set(tools):
        raise ValueError('thin_dynamic_contract_incomplete')
    return {'anyOf': alternatives}


def prepare(envelope, full_payload, *, request_id, version=VERSION, audit_policy=LEGACY,
            mapping_policy=STRICT, reference_policy=LEGACY_REFERENCE):
    """Detach a payload and bind only proven constant management fields.

    The feature flag belongs to the caller: do not call for legacy requests.
    ``request_id`` is a host identifier, never model-selected metadata.
    """
    if version != VERSION or not isinstance(request_id, str) or not request_id:
        raise ValueError('thin_identity_required')
    validate_policy(audit_policy)
    validate_mapping_policy(mapping_policy)
    validate_reference_policy(reference_policy)
    if not isinstance(envelope, dict) or not isinstance(envelope.get('state'), dict):
        raise ValueError('thin_envelope_required')
    payload = copy.deepcopy(full_payload)
    try:
        original = payload['response_format']['json_schema']['schema']
        props = original['properties']
        if set(props) != {'tool', 'parameters', 'reason', 'evidence_ids'}:
            raise ValueError('thin_action_contract')
        schema = _action_schema(original)
    except (KeyError, TypeError):
        raise ValueError('thin_action_contract') from None
    bound = {'action': {}, 'parameters': {}}
    if audit_policy != LEGACY:
        bound['audit_policy'] = audit_policy
    if mapping_policy != STRICT:
        bound['mapping_policy'] = mapping_policy
    if reference_policy != LEGACY_REFERENCE:
        bound['reference_policy'] = reference_policy
    tools = props['tool'].get('enum', [])
    if len(tools) == 1:
        bound['action']['tool'] = tools[0]
    if props['evidence_ids'].get('type') == 'array' and props['evidence_ids'].get('maxItems') == 0:
        bound['action']['evidence_ids'] = []
    # Only remove hashes from a fixed tool's known parameter schema. Constants
    # must match the already frozen context; never synthesize a fresh hash.
    if len(tools) == 1:
        params = original['properties']['parameters'].get('properties', {})
        for name in HASH_FIELDS:
            if name not in params:
                continue
            value = envelope['state'].get(name)
            choice = params[name]
            if not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
                raise ValueError('thin_hash_binding_missing')
            if choice.get('enum') != [value] and choice.get('const') != value:
                raise ValueError('thin_hash_binding_mismatch')
            bound['parameters'][name] = value
    alternatives = schema.get('anyOf', [schema])
    for alternative in alternatives:
        for name in bound['action']:
            alternative['properties'].pop(name)
            alternative['required'].remove(name)
        for name in bound['parameters']:
            parameter = alternative['properties']['parameters']
            parameter['properties'].pop(name)
            parameter['required'].remove(name)
    from ada.adapters import relation_representation as representation
    if representation.enabled(envelope['state']):
        schema, bound[representation.KEY] = representation.project(payload, schema, envelope)
    payload['response_format']['json_schema']['schema'] = schema
    payload['response_format']['json_schema']['name'] = ('ada_thin_action_v1' if audit_policy == LEGACY
                                                       else 'ada_thin_action_audit_v2')
    # Earlier prompts describe the full action. Explicitly state that the wire
    # schema wins for management fields, without rewriting any business prompt.
    omitted = sorted(bound['action']) + ['parameters.' + k for k in sorted(bound['parameters'])]
    instruction = ('Wire interface thin-contract-v1: follow the supplied response schema. '
                   'Preserve reason and all business fields. Host-bound fields must not be output: '
                   + (', '.join(omitted) if omitted else 'none')
                   + '. Host validation remains authoritative; schema validity is not acceptance.')
    messages = payload.get('messages')
    if (not isinstance(messages, list) or not messages or messages[0].get('role') != 'system'
            or not isinstance(messages[0].get('content'), str)):
        raise ValueError('thin_system_message_required')
    messages[0]['content'] += '\n' + instruction
    return payload, Binding(VERSION, request_id, digest(envelope), digest(full_payload),
                            digest(payload), canonical(schema).decode(), canonical(bound).decode())


def _shape(value, schema):
    """Check wire shape only. Business/state semantics remain with the host."""
    if 'anyOf' in schema:
        for choice in schema['anyOf']:
            try:
                _shape(value, choice)
                return
            except ValueError:
                pass
        raise ValueError('thin_wire_shape')
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError('thin_wire_choice')
    if 'const' in schema and value != schema['const']:
        raise ValueError('thin_wire_choice')
    kind = schema.get('type')
    if isinstance(kind, list):
        return _shape(value, {'anyOf': [dict(schema, type=k) for k in kind]})
    types = {'object': dict, 'array': list, 'string': str, 'integer': int,
             'number': (int, float), 'boolean': bool, 'null': type(None)}
    if kind and (not isinstance(value, types[kind]) or kind in {'integer', 'number'} and isinstance(value, bool)):
        raise ValueError('thin_wire_type')
    if kind == 'object':
        props = schema.get('properties', {})
        if not set(schema.get('required', [])) <= value.keys():
            raise ValueError('thin_wire_required')
        extra = value.keys() - props.keys()
        additional = schema.get('additionalProperties', True)
        if extra and additional is False:
            raise ValueError('thin_wire_extra_field')
        if not schema.get('minProperties', 0) <= len(value) <= schema.get('maxProperties', float('inf')):
            raise ValueError('thin_wire_object_size')
        for name, item in value.items():
            if name in props:
                _shape(item, props[name])
            elif isinstance(additional, dict):
                _shape(item, additional)
    elif kind == 'array':
        if not schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', float('inf')):
            raise ValueError('thin_wire_array_size')
        for item in value:
            _shape(item, schema.get('items', {}))
    elif kind == 'string':
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', float('inf')):
            raise ValueError('thin_wire_text_size')
    elif kind in {'integer', 'number'}:
        if not schema.get('minimum', float('-inf')) <= value <= schema.get('maximum', float('inf')):
            raise ValueError('thin_wire_number')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('thin_duplicate_json_key')
        result[key] = value
    return result


def expand_action(raw, binding, current_envelope, *, request_id, audit_policy=LEGACY,
                  mapping_policy=STRICT, reference_policy=LEGACY_REFERENCE):
    """Expand and shape-check the original Action before any grouping.

    Full host tool validation MUST run after this function before committing.
    Exact envelope equality detects changed supplied permissions/state. Only
    the caller can check actual external permission revocation and replay use.
    """
    if (not isinstance(binding, Binding) or binding.version != VERSION
            or request_id != binding.request_id or digest(current_envelope) != binding.envelope_sha256):
        raise ValueError('thin_stale_binding')
    validate_policy(audit_policy)
    validate_mapping_policy(mapping_policy)
    validate_reference_policy(reference_policy)
    bound = json.loads(binding.fields_json)
    bound_policy = validate_policy(bound['audit_policy'] if 'audit_policy' in bound else LEGACY)
    if bound_policy != audit_policy:
        raise ValueError('thin_audit_policy_mismatch')
    if validate_mapping_policy(bound.get('mapping_policy', STRICT)) != mapping_policy:
        raise ValueError('thin_mapping_policy_mismatch')
    if validate_reference_policy(bound.get('reference_policy', LEGACY_REFERENCE)) != reference_policy:
        raise ValueError('thin_reference_policy_mismatch')
    try:
        value = json.loads(raw, object_pairs_hook=_unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('thin_non_json_number')))
    except (json.JSONDecodeError, TypeError):
        raise ValueError('thin_invalid_json') from None
    _shape(value, json.loads(binding.schema_json))
    from ada.adapters import relation_representation as representation
    if representation.check_binding(bound, current_envelope):
        value = representation.output_from_wire(value, current_envelope)
    for name, item in bound['action'].items():
        if name in value:
            raise ValueError('thin_bound_field_supplied')
        value[name] = item
    for name, item in bound['parameters'].items():
        if name in value['parameters']:
            raise ValueError('thin_bound_field_supplied')
        value['parameters'][name] = item
    Action.parse(value, audit_policy=audit_policy)
    return value


def interpret(raw, binding, current_envelope, *, request_id, audit_policy=LEGACY,
              mapping_policy=STRICT, reference_policy=LEGACY_REFERENCE):
    """One post-expansion normalization boundary, with original-position receipt."""
    value = expand_action(raw, binding, current_envelope, request_id=request_id,
                          audit_policy=audit_policy, mapping_policy=mapping_policy, reference_policy=reference_policy)
    value, receipt = normalize(value, mapping_policy)
    return canonical(value).decode(), receipt


def expand(raw, binding, current_envelope, *, request_id, audit_policy=LEGACY,
           mapping_policy=STRICT, reference_policy=LEGACY_REFERENCE):
    """Return the canonical Action; the ledger retains the original wire text."""
    return interpret(raw, binding, current_envelope, request_id=request_id,
                     audit_policy=audit_policy, mapping_policy=mapping_policy, reference_policy=reference_policy)[0]
