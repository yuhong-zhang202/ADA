"""Opt-in relation reasoning contracts. Structure is not semantic acceptance.

No case IDs, domain answers, scoring rules or source paths are used here.
"""
import copy
import re

from ada.adapters.catalog import digest
from ada.domain.readiness import DataRequirement, MAX_REQUIREMENTS, validate_revision, validate_scope

VERSION = 'relation-reasoning-v1'
PHASE_TO_TOOL = {'relation_plan': 'plan_relations', 'relation_draft': 'draft_related_requirements',
                 'relation_critique': 'critique_relations', 'relation_repair': 'repair_relations'}
TOOLS = set(PHASE_TO_TOOL.values())
FIELDS = {'capability', 'description', 'entities', 'information', 'relationships', 'freshness',
          'source_conditions', 'dependencies', 'acceptance', 'alternative'}


def obj(**fields):
    return {'type': 'object', 'properties': fields, 'required': list(fields), 'additionalProperties': False}


def arr(item, limit, minimum=0):
    return {'type': 'array', 'items': item, 'minItems': minimum, 'maxItems': limit}


def txt(limit=300):
    return {'type': 'string', 'minLength': 1, 'maxLength': limit}


IDENT = dict(txt(40), pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,39}$')
BASIS = obj(clause_id=IDENT, quote=txt(800))
OPERATION = obj(id=IDENT, basis=BASIS, action=txt(), input_facts=arr(txt(), 20, 1),
                computed_outputs=arr(txt(), 20), applicability=txt())
RELATION = obj(id=IDENT, operation_ids=arr(IDENT, 32, 1), basis=BASIS,
               kind={'enum': ['comparison', 'composition', 'allocation', 'deduplication', 'precedence', 'conditional']},
               description=txt(800), operands=arr(txt(), 20, 1), object_unit_scope=txt(),
               time_perspective=txt(), trigger_alternatives_unknowns=txt())
PLAN = obj(operations=arr(OPERATION, 32, 1), relations=arr(RELATION, 64))
PLAN_PATCH = obj(operations=arr(OPERATION, 32), relations=arr(RELATION, 64))
TARGET = obj(requirement_id=IDENT, field={'enum': sorted(FIELDS)}, quote=txt(800))
MAPPING = obj(item_id=IDENT, targets=arr(TARGET, 8, 1))
FINDING = obj(id=IDENT, kind={'enum': ['missing_requirement', 'missing_relation', 'unsupported_condition', 'uncertain']},
              basis=BASIS, requirement_quotes=arr(TARGET, 8), missing_or_unsupported=txt(800),
              admissible_situation=txt(800), affected_scope=txt())
CRITIQUE = obj(findings=arr(FINDING, 40), coverage_note=txt(800))
DISPOSITION = obj(issue_id=IDENT, decision={'enum': ['accept', 'reject_with_basis', 'unresolved']},
                  basis=BASIS, rationale=txt(800), affected_requirement_ids=arr(IDENT, 40))


def parameters_schema(tool, requirement_schema):
    if tool == 'plan_relations': return obj(plan=PLAN)
    if tool == 'draft_related_requirements':
        return obj(requirements=arr(requirement_schema, MAX_REQUIREMENTS, 1), mappings=arr(MAPPING, 96))
    if tool == 'critique_relations':
        return obj(requirements_sha256=txt(64), critique=CRITIQUE)
    if tool == 'repair_relations':
        return obj(requirements_sha256=txt(64), plan_sha256=txt(64), critique_sha256=txt(64),
                   plan_updates=PLAN_PATCH, updates=arr(requirement_schema, MAX_REQUIREMENTS),
                   mappings=arr(MAPPING, 96, 1), dispositions=arr(DISPOSITION, 40))
    raise ValueError('relation_tool_unknown')


def shape(value, schema):
    """Validate the small explicitly supported schema subset, never ignore a keyword."""
    if set(schema) - {'type', 'properties', 'required', 'additionalProperties', 'items', 'minItems',
                      'maxItems', 'minLength', 'maxLength', 'pattern', 'enum'}:
        raise ValueError('relation_schema_unsupported')
    if 'enum' in schema and value not in schema['enum']: raise ValueError('relation_enum')
    kind = schema.get('type')
    if kind == 'object':
        if not isinstance(value, dict) or set(value) != set(schema['properties']):
            raise ValueError('relation_object_shape')
        for k, s in schema['properties'].items(): shape(value[k], s)
    elif kind == 'array':
        if not isinstance(value, list) or not schema.get('minItems', 0) <= len(value) <= schema['maxItems']:
            raise ValueError('relation_array_size')
        for v in value: shape(v, schema['items'])
    elif kind == 'string':
        if not isinstance(value, str) or not value.strip() or not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', float('inf')):
            raise ValueError('relation_text_size')
        if 'pattern' in schema and re.fullmatch(schema['pattern'], value) is None:
            raise ValueError('relation_id')
    elif kind is not None:
        raise ValueError('relation_schema_type')


def basis_valid(basis, specification):
    clauses = {c['id']: c['text'] for c in specification['clauses']}
    rules=specification.get('confirmed_business_reference')
    if rules is not None:
        provenance=specification.get('business_reference_provenance',{})
        if (rules.get('classification')!='synthetic_business_rule'
                or provenance.get('source_sha256')!=digest(rules)):
            raise ValueError('relation_business_basis_unverified')
        facts=rules.get('facts',[])
        ids=[f['id'] for f in facts]
        if len(ids)!=len(set(ids)) or set(ids)&set(clauses):
            raise ValueError('relation_business_basis_ambiguous')
        clauses.update({f['id']:f['text'] for f in facts})
    if basis['clause_id'] not in clauses or basis['quote'] not in clauses[basis['clause_id']]:
        raise ValueError('relation_basis_missing')


def validate_plan(plan, specification, previous=None):
    shape(plan, PLAN)
    items = plan['operations'] + plan['relations']
    ids = [v['id'] for v in items]
    if len(set(ids)) != len(ids): raise ValueError('relation_duplicate_item')
    for item in items: basis_valid(item['basis'], specification)
    ops = {v['id'] for v in plan['operations']}
    if not {c['id'] for c in specification['clauses']} <= {v['basis']['clause_id'] for v in plan['operations']}:
        raise ValueError('relation_clause_coverage')
    for r in plan['relations']:
        if len(set(r['operation_ids'])) != len(r['operation_ids']) or not set(r['operation_ids']) <= ops:
            raise ValueError('relation_operation_reference')
    if previous:
        for category in ('operations', 'relations'):
            if not {x['id'] for x in previous[category]} <= {x['id'] for x in plan[category]}:
                raise ValueError('relation_plan_cannot_drop_items')


def validate_target(target, requirements):
    by_id = {r['id']: r for r in requirements}
    r = by_id.get(target['requirement_id'])
    if not r or target['field'] not in FIELDS: raise ValueError('relation_target_missing')
    value = r[target['field']]
    texts = value if isinstance(value, list) else [value]
    if not any(target['quote'] in x for x in texts): raise ValueError('relation_target_quote_missing')
    return r['version']


def validate_mappings(mappings, plan, requirements, *, complete):
    shape(mappings, arr(MAPPING, 96))
    expected = {x['id'] for key in ('operations', 'relations') for x in plan[key]}
    ids = [m['item_id'] for m in mappings]
    if len(ids) != len(set(ids)) or not set(ids) <= expected or complete and set(ids) != expected:
        raise ValueError('relation_mapping_coverage')
    bound = copy.deepcopy(mappings)
    for m in bound:
        for t in m['targets']: t['requirement_version'] = validate_target(t, requirements)
    return {'mappings': bound, 'plan_sha256': digest(plan), 'requirements_sha256': digest(requirements),
            'formal_acceptance': False}


def validate_critique(critique, requirements, specification):
    shape(critique, CRITIQUE)
    ids = [x['id'] for x in critique['findings']]
    if len(set(ids)) != len(ids): raise ValueError('relation_issue_duplicate')
    for issue in critique['findings']:
        basis_valid(issue['basis'], specification)
        if not issue['requirement_quotes'] and issue['kind'] not in {'missing_requirement', 'uncertain'}:
            raise ValueError('relation_issue_reference_required')
        for target in issue['requirement_quotes']: validate_target(target, requirements)


def apply_repair(state, parameters, specification):
    """Validate complete candidate before returning it; caller applies atomically."""
    if (parameters['requirements_sha256'] != digest(state['requirements']) or
        parameters['plan_sha256'] != digest(state['relation_plan']) or
        parameters['critique_sha256'] != digest(state['relation_critique'])):
        raise ValueError('relation_stale_patch')
    plan = copy.deepcopy(state['relation_plan'])
    for category in ('operations', 'relations'):
        patch = parameters['plan_updates'][category]
        if len({v['id'] for v in patch}) != len(patch): raise ValueError('relation_duplicate_plan_update')
        values = {v['id']: v for v in plan[category]}
        values.update({v['id']: v for v in patch})
        plan[category] = list(values.values())
    validate_plan(plan, specification, state['relation_plan'])
    refs = {c['id'] for c in specification['clauses']}
    updates = [DataRequirement.parse(r, refs).record() for r in parameters['updates']]
    new = {r['id']: r for r in updates}
    if len(new) != len(updates): raise ValueError('relation_duplicate_update')
    old = {r['id']: r for r in state['requirements']}
    merged = [new.get(r['id'], r) for r in state['requirements']] + [r for r in updates if r['id'] not in old]
    if not 1 <= len(merged) <= MAX_REQUIREMENTS: raise ValueError('requirement_count')
    validate_revision(state['requirements'], merged)
    validate_scope(merged, state['manifest'].get('validation_scope'))
    if any(not set(r['dependencies']) <= {v['id'] for v in merged} or r['id'] in r['dependencies'] for r in merged):
        raise ValueError('requirement_dependencies')
    mapping = validate_mappings(parameters['mappings'], plan, merged, complete=True)
    dispositions = parameters['dispositions']; shape(dispositions, arr(DISPOSITION, 40))
    issues = {x['id']: x for x in state['relation_critique']['findings']}
    if len(dispositions) != len(issues) or {x['issue_id'] for x in dispositions} != set(issues):
        raise ValueError('relation_issue_disposition_missing')
    for d in dispositions:
        basis_valid(d['basis'], specification)
        affected = d['affected_requirement_ids']
        if len(set(affected)) != len(affected) or not set(affected) <= {r['id'] for r in merged}:
            raise ValueError('relation_disposition_reference')
        # Recording an accepted defect without ANY actual change is not a repair.
        # This checks bytes only, never that a real defect has been fixed.
        if d['decision'] == 'accept' and (not affected or not any(k in new and new[k] != old.get(k) for k in affected)):
            raise ValueError('relation_accepted_issue_without_change')
    return merged, copy.deepcopy(plan), mapping, copy.deepcopy(dispositions)
