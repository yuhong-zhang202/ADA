"""Host-assigned draft IDs. Content and all reference choices remain model decisions."""
from ada.adapters.catalog import digest
from ada.domain.readiness import MAX_REQUIREMENTS

VERSION = 'incremental-requirements-v4'
NEW_ROWS = 'new_requirements'
OWNED = ('id', 'specification_refs', 'coverage')


def slots(state):
    existing = {row['id'] for row in state['requirements']}
    count = state['current_clause_requirement_limit']
    if type(count) is not int or not 1 <= count <= MAX_REQUIREMENTS - len(existing):
        raise ValueError('incremental_draft_capacity_invalid')
    # Legacy identifiers may be arbitrary. Never allocate an already published ID.
    available = (f'req{i}' for i in range(1, MAX_REQUIREMENTS + 1) if f'req{i}' not in existing)
    return [next(available) for _ in range(count)]


def scope(state):
    clause = state['current_clause']['id']
    deep = (state.get('validation_scope') or {}).get('deep_clause_ids', [clause])
    return [clause], 'deep' if clause in deep else 'not_evaluated'


def guidance(envelope):
    state = envelope['state']
    clause = state['current_clause']['id']
    operations = {row['id'] for row in state['relation_plan']['operations'] if clause in row['clause_refs']}
    relevant = [row['source_id'] for row in state['source_obligation_plan']['rows']
                if row['source_id'] == clause or operations.intersection(row['operation_ids'])]
    return {'current_clause': clause, 'new_ids_in_row_order': slots(state),
            'read_only_existing_ids': [r['id'] for r in state['requirements']],
            'planned_source_rows_for_this_clause': relevant}


INSTRUCTIONS = {
    'relation_draft': (
        ' Submit only new_requirements for this clause. Prior definitions in context.state.requirements are read-only. '
        'Each new row receives the ID at the same position in draft_submission.new_ids_in_row_order. '
        'Omit id, coverage and specification_refs. Use actual existing IDs or IDs of rows you submit for dependencies '
        'and mapping targets. Refer to a shared earlier requirement by ID, without re-emitting its text. '
        '提交前，逐条对照本条款原文、企业规则和 draft_submission.planned_source_rows_for_this_clause 对应的规划记录。'
        '逐个核对适用对象、数量口径与单位、计算和时间条件、例外，以及谁提供事实、谁有最终决定权。'
        '把每个适用条件写进本次新增或已引用需求的实际文字；已有需求欠缺的条件写成新的补充需求。'
        '原文优先，并检查规划可能遗漏的条件。未说明的内容保留未知，不补造业务规则。'),
    'relation_critique': (
        ' 从正常原文逐项独立核对每个明确条件，查看目标需求的实际文字。'
        '逐一检查数量口径与单位、计算和时间条件、例外及最终决定人。'
        '一个来源含多项条件时，任一实质条件未落在需求或明确依赖中，就通过现有 source_reviews 和 findings 报告具体缺口。'),
    'relation_repair': (
        ' 对照正常原文、规划中识别的数据条件和独立批评逐项修订。'
        '把决定业务结果的适用对象、单位、计算或时间条件、例外及权限写入对应需求正文。修订后再核对原文，不用映射代替条件。'),
}


def schema(schema, state):
    parameters = schema['properties']['parameters']
    rows = parameters['properties'].pop('requirements')
    parameters['properties'][NEW_ROWS] = rows
    parameters['required'] = [NEW_ROWS if key == 'requirements' else key for key in parameters['required']]
    item = rows['items']
    for key in OWNED:
        del item['properties'][key]
        item['required'].remove(key)
    rows['maxItems'] = len(slots(state))
    return schema


def business_content(row):
    return digest({k: v for k, v in row.items() if k not in (*OWNED, 'version')})


def decode(parameters, state):
    rows = parameters.pop(NEW_ROWS)
    ids = slots(state)
    refs, coverage = scope(state)
    existing = {business_content(row) for row in state['requirements']}
    new = []
    if not 1 <= len(rows) <= len(ids):
        raise ValueError('incremental_draft_row_count')
    for name, row in zip(ids, rows):
        if any(key in row for key in OWNED):
            raise ValueError('incremental_draft_identity_host_owned')
        content = business_content(row)
        if content in existing:
            raise ValueError('incremental_draft_repeated_content')
        existing.add(content)
        new.append(dict(row, id=name, specification_refs=list(refs), coverage=coverage))
    parameters['requirements'] = new


def encode(parameters, state):
    rows = parameters.pop('requirements')
    ids = slots(state)
    refs, coverage = scope(state)
    if (not 1 <= len(rows) <= len(ids) or any(
            (row['id'], row['specification_refs'], row['coverage']) != (name, refs, coverage)
            for name, row in zip(ids, rows))):
        raise ValueError('incremental_draft_identity_mismatch')
    parameters[NEW_ROWS] = [{k: v for k, v in row.items() if k not in OWNED} for row in rows]
