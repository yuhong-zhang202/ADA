"""Opt-in source-by-source bookkeeping, never a semantic acceptance oracle."""
import copy
from ada.adapters.catalog import digest
from ada.domain import relation_contract_v2 as c

POLICY = 'normal-source-review-v1'
KEY = 'normal_source_review'
PLAN_KEY = 'source_obligations'
REVIEW_KEY = 'source_reviews'


def validate_policy(manifest):
    if KEY not in manifest:
        return False
    value = manifest[KEY]
    if value != POLICY or manifest.get('relation_reasoning') != 'relation-reasoning-v3':
        raise ValueError('normal_source_review_policy_invalid')
    return value == POLICY


def rows_schema(tool, source_ids):
    source = {'enum': list(source_ids)}
    if tool == 'plan_relations':
        row = c.obj(source_id=source, applicability={'enum':['applies','not_applicable','uncertain']},
            rationale=c.txt(800), available_facts=c.arr(c.txt(), 12),
            required_facts=c.arr(c.txt(), 12), computed_outputs=c.arr(c.txt(), 12),
            operation_ids=c.arr(c.IDENT, 32))
    elif tool == 'critique_relations':
        row = c.obj(source_id=source, verdict={'enum':['covered','gap','uncertain','not_applicable']},
            rationale=c.txt(800), requirement_targets=c.arr(c.TARGET, 8), finding_ids=c.arr(c.IDENT, 40))
    else:
        raise ValueError('normal_source_review_tool_invalid')
    return c.arr(row, len(source_ids), len(source_ids))


def bind_rows(tool, rows, parameters, specification, requirements):
    """Check external output once; copy exact normal authority without inference."""
    catalog = c.sources(specification)
    c.shape(rows, rows_schema(tool, catalog))
    ids = [row['source_id'] for row in rows]
    if len(set(ids)) != len(ids) or set(ids) != set(catalog):
        raise ValueError('normal_source_review_coverage')
    if tool == 'plan_relations':
        operations = {op['id']: op for op in parameters['plan']['operations']}
        for row in rows:
            chosen = row['operation_ids']
            if len(chosen) != len(set(chosen)) or not set(chosen) <= operations.keys():
                raise ValueError('normal_source_operation_reference')
            if any(row['source_id'] not in operations[i]['basis']['source_ids'] for i in chosen):
                raise ValueError('normal_source_operation_basis')
            if row['applicability'] == 'applies' and (not chosen or not any(row[k] for k in ('available_facts','required_facts','computed_outputs'))):
                raise ValueError('normal_source_obligation_required')
    else:
        findings = {f['id']: f for f in parameters['critique']['findings']}
        linked = set()
        for row in rows:
            chosen = row['finding_ids']
            if len(chosen) != len(set(chosen)) or not set(chosen) <= findings.keys():
                raise ValueError('normal_source_finding_reference')
            if any(row['source_id'] not in findings[i]['basis']['source_ids'] for i in chosen):
                raise ValueError('normal_source_finding_basis')
            targets = row['requirement_targets']
            if len({(t['requirement_id'],t['field'],t['index']) for t in targets}) != len(targets):
                raise ValueError('normal_source_duplicate_target')
            for target in targets:
                c.bind_target(target, requirements)
            if row['verdict'] == 'covered' and (not targets or chosen):
                raise ValueError('normal_source_covered_evidence_required')
            if row['verdict'] in {'gap','uncertain'} and not chosen:
                raise ValueError('normal_source_finding_required')
            if row['verdict'] == 'not_applicable' and chosen:
                raise ValueError('normal_source_not_applicable_has_findings')
            linked.update(chosen)
        if linked != set(findings):
            raise ValueError('normal_source_untracked_finding')
    return {'policy':POLICY,'rows':copy.deepcopy(rows),
        'normal_sources':[copy.deepcopy(catalog[i]) for i in ids],
        'requirements_sha256':digest(requirements) if tool=='critique_relations' else None,
        'formal_acceptance':False}


INSTRUCTIONS = {
 'relation_plan': '逐项处理 normal_source_ids 中每个正常说明或规则，source_obligations 不得漏项。保留原文语言和专业名词，技术ID无需翻译。为每个来源分别说明已知输入、仍需取得的事实、目标Agent自行计算的结果及适用条件；复合规则逐项展开，不能只写来源ID或标签。由你选择 operation_ids，必须引用该来源的操作。真正不适用要解释，未知标 uncertain；程序仅登记，不证明语义正确。',
 'relation_draft': '用正常资料原有语言和专业名词表达完整需求，不随意翻译专有业务概念。把规划的实际数据义务写入需求正文，说明对象、所需事实、适用条件与用途；按任务需要表达数量、时间、来源及依赖，不强制无关维度。区分已发生事实和计划预测、必要输入和目标Agent计算输出。字段名、原文引用和映射不能代替完整含义。',
 'relation_critique': '不参考先前规划或自评，按 normal_source_ids 对每个正常来源逐项检查完整候选。source_reviews 给出 covered/gap/uncertain/not_applicable、原文依据及具体含义说明。covered 必须指向真实需求字段且无finding；gap/uncertain 必须关联同来源的具体finding；不适用须解释且不能关联finding。复合规则要检查各项必要含义，不因引用ID或字段存在就视为覆盖。所有finding至少由一项来源复核记录追踪。不得因没有实际业务数据而把正确的数据需求判为遗漏。',
 'relation_repair': '结合逐来源复核和完整正常资料修订实际需求内容，逐项处置缺口；保留专业原意与条件，不用新增链接替代业务含义，不把待确认条件编造成已知事实。来源复核是可错的模型意见，不是验收。',
}
