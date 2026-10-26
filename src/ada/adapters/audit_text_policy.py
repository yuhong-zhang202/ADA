"""Apply the approved audit policy after constructing the unchanged v1 wire."""
import copy
import json

from ada.domain.action_audit import LEGACY, SEPARATED, validate_policy

INSTRUCTION = (
    'Host audit policy action-audit-v2: top-level reason must be nonblank text. '
    'Aim for at most 600 characters; longer audit prose is retained in full with '
    'a concision warning, not a business rejection. This changes no nested text '
    'limit, tool parameter, evidence, permission, business or resource constraint. '
    'Audit prose cannot grant authority or substitute for structured evidence.')


def _public_existing_limits(schema, content):
    """Expose existing executor checks; never change legacy or business logic."""
    alternatives = []
    if 'allOf' in schema:
        for branch in schema['allOf']:
            alternatives.append((branch['if']['properties']['tool']['const'],
                                 branch['then']['properties']['parameters']['properties']))
    else:
        tools = schema['properties']['tool'].get('enum', [])
        if len(tools) == 1:
            alternatives.append((tools[0], schema['properties']['parameters'].get('properties', {})))
    for tool, fields in alternatives:
        if tool == 'clarify_rules':
            fields['questions'] = {'type':'array','minItems':1,'maxItems':20,
                                   'items':{'type':'string','minLength':1,'maxLength':800}}
            if tool in content.get('tools', {}):
                content['tools'][tool]['questions'] = ('Submit 1..20 questions, each 1..800 characters. '
                                                      + content['tools'][tool]['questions'])
        if tool == 'test_relationship':
            for key in ('keys', 'target_keys'):
                fields[key] = dict(fields[key], minItems=1)
            if tool in content.get('tools', {}):
                content['tools'][tool]['keys'] = 'Nonempty list of known source fields.'
                content['tools'][tool]['target_keys'] = ('Nonempty list of known target fields, same length as keys. '
                                                        'Exact tuple equality, not a semantic match.')


def apply_payload(payload, policy):
    validate_policy(policy)
    if policy == LEGACY:
        return payload
    result = copy.deepcopy(payload)
    schema = result['response_format']['json_schema']['schema']
    reason = schema['properties']['reason']
    if reason.get('type') != 'string' or reason.get('maxLength') != 600:
        raise ValueError('action_audit_legacy_reason_contract_changed')
    reason.pop('maxLength')
    reason['minLength'] = 1
    result['response_format']['json_schema']['name'] += '_audit_v2'
    system = result['messages'][0]['content']
    system = system.replace('reason <=600 characters: ', 'reason: ')
    system = system.replace('reason (<=600 characters) and explanation', 'reason and explanation')
    result['messages'][0]['content'] = system + '\n' + INSTRUCTION
    content = json.loads(result['messages'][1]['content'])
    _public_existing_limits(schema, content)
    if 'response_schema' in content:
        content['response_schema'] = copy.deepcopy(schema)
    result['messages'][1]['content'] = json.dumps(content, ensure_ascii=False,
                                                 sort_keys=True, separators=(',', ':'))
    return result
