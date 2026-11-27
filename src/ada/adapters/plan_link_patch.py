"""The model selects missing rule-to-operation links; the host retains the full plan."""
import copy
import json

from ada.adapters.catalog import canonical

REPRESENTATION = 'incremental-requirements-short-links-v5'
VERSION = 'contract-repair-plan-link-patch-v2'


def enabled(state):
    return state.get('relation_representation') == REPRESENTATION and state.get('phase') == 'relation_plan'


def domains(plan):
    candidate = json.loads(plan.candidate_json)
    operations = candidate['parameters']['plan']['operations']
    ids = [row['id'] for row in operations]
    rules = [target['values'][0] for target in json.loads(plan.targets_json)]
    if (not ids or not rules or any(not isinstance(key, str) or not key for key in [*ids, *rules])
            or len(ids) != len(set(ids)) or len(rules) != len(set(rules))):
        from ada.adapters.contract_repair import ContractRepairError
        raise ContractRepairError('ambiguous_plan_link_patch_domain')
    return rules, ids


def payload(original, plan):
    rules, ops = domains(plan)
    choice = {'type':'array', 'minItems':1, 'maxItems':len(ops),
              'items':{'type':'string','enum':ops}}
    links = {'type':'object', 'properties':{rule:choice for rule in rules},
             'required':rules, 'additionalProperties':False}
    schema = {'type':'object', 'properties':{'links':links}, 'required':['links'], 'additionalProperties':False}
    from ada.adapters.readiness_schema import validate_native_schema
    validate_native_schema(schema)
    result = copy.deepcopy(original)
    # Preserve the actual source context, including the shared dictionary if one was used.
    # Replace the parent's full-plan output instruction and schema together.
    source_messages = [m['content'] for m in original['messages'] if m['role']=='user']
    content = {'source_context': [json.loads(value) for value in source_messages],
               'read_only_plan':json.loads(plan.candidate_json)['parameters'],
               'missing_rule_ids':rules, 'existing_operation_ids':ops}
    result['messages'] = [
        {'role':'system','content':(
            '你在修正规则与规划动作之间的引用。业务原文和已有计划均为只读资料。'
            '对 missing_rule_ids 中的每条规则，根据原文和动作的含义选择一个或多个已有动作 ID。'
            '只返回一个 JSON 对象，字段 links 的键是缺关联的规则 ID，值是动作 ID 数组。'
            '每条缺失规则都要填写，同一条规则下的动作不要重复。已有规划由程序保留。')},
        {'role':'user','content':canonical(content).decode()}]
    result['response_format'] = {'type':'json_schema','json_schema':{
        'name':'rule_operation_links', 'strict':True, 'schema':schema}}
    return result


def merge(plan, patch):
    from ada.adapters.contract_repair import ContractRepairError
    rules, ops = domains(plan)
    if not isinstance(patch, dict) or set(patch) != {'links'}:
        raise ContractRepairError('plan_link_patch_only_links_allowed')
    links = patch['links']
    if not isinstance(links, dict) or set(links) != set(rules):
        raise ContractRepairError('plan_link_patch_rule_set_changed')
    result = json.loads(plan.candidate_json)
    indexed = {op['id']:op for op in result['parameters']['plan']['operations']}
    for rule in rules:
        selected = links[rule]
        if (not isinstance(selected,list) or not 1 <= len(selected) <= len(ops)
                or any(not isinstance(op,str) or op not in indexed for op in selected)
                or len(set(selected)) != len(selected)):
            raise ContractRepairError('plan_link_patch_invalid_operation_selection')
        for op in selected:
            indexed[op]['basis']['sources'][rule] = 1
    return result
