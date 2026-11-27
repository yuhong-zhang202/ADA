"""Versioned source selections, explicit coverage and field pointers.

The model chooses every source and target. Host receipts copy exact selected
content; neither a valid reference nor complete coverage proves semantic quality.
"""
import copy
from ada.adapters.catalog import digest
from ada.domain import relation_reasoning as old
from ada.domain.readiness import DataRequirement,MAX_REQUIREMENTS,validate_revision,validate_scope
from ada.domain.reference_policy import LEGACY, ANCHORED, validate_policy, policy_from_manifest

VERSION='relation-reasoning-v2'
PHASE_TO_TOOL=old.PHASE_TO_TOOL
TOOLS=old.TOOLS
obj,arr,txt,IDENT=old.obj,old.arr,old.txt,old.IDENT
BASIS=obj(source_ids=arr(IDENT,20,1))
OPERATION=copy.deepcopy(old.OPERATION)
OPERATION['properties'].update(basis=BASIS,clause_refs=arr(IDENT,20,1))
OPERATION['required'].append('clause_refs')
RELATION=copy.deepcopy(old.RELATION);RELATION['properties']['basis']=BASIS
PLAN=obj(operations=arr(OPERATION,32,1),relations=arr(RELATION,64))
PLAN_PATCH=obj(operations=arr(OPERATION,32),relations=arr(RELATION,64))
TARGET=obj(requirement_id=IDENT,field={'enum':sorted(old.FIELDS)},index={'type':['integer','null'],'minimum':0,'maximum':19})
MAPPING=obj(item_id=IDENT,targets=arr(TARGET,8,1))
FINDING=copy.deepcopy(old.FINDING)
FINDING['properties'].pop('requirement_quotes');FINDING['required'].remove('requirement_quotes')
FINDING['properties'].update(basis=BASIS,requirement_targets=arr(TARGET,8))
FINDING['required'].append('requirement_targets')
CRITIQUE=obj(findings=arr(FINDING,40),coverage_note=txt(800))
DISPOSITION=copy.deepcopy(old.DISPOSITION);DISPOSITION['properties']['basis']=BASIS


def shape(value,schema):
    allowed={'type','properties','required','additionalProperties','items','minItems','maxItems',
             'minLength','maxLength','pattern','enum','minimum','maximum'}
    if set(schema)-allowed:raise ValueError('relation_schema_unsupported')
    kind=schema.get('type')
    if kind==['integer','null']:
        if value is not None and (type(value) is not int or not schema['minimum']<=value<=schema['maximum']):
            raise ValueError('relation_pointer_index_type')
    elif kind=='object':
        if not isinstance(value,dict) or set(value)!=set(schema['properties']):raise ValueError('relation_object_shape')
        for k,s in schema['properties'].items():shape(value[k],s)
    elif kind=='array':
        if not isinstance(value,list) or not schema.get('minItems',0)<=len(value)<=schema['maxItems']:
            raise ValueError('relation_array_size')
        for v in value:shape(v,schema['items'])
    else:old.shape(value,schema)


def critique_schema(*, reference_policy=LEGACY):
    validate_policy(reference_policy)
    if reference_policy == LEGACY:
        return CRITIQUE
    result = copy.deepcopy(CRITIQUE)
    finding = result['properties']['findings']['items']
    finding['properties']['requirement_anchors'] = arr(IDENT, 8)
    finding['required'].append('requirement_anchors')
    return result


def parameters_schema(tool,requirement_schema,*,reference_policy=LEGACY):
    validate_policy(reference_policy)
    if tool=='plan_relations':return obj(plan=PLAN)
    if tool=='draft_related_requirements':return obj(requirements=arr(requirement_schema,MAX_REQUIREMENTS,1),mappings=arr(MAPPING,96))
    if tool=='critique_relations':return obj(requirements_sha256=txt(64),critique=critique_schema(reference_policy=reference_policy))
    if tool=='repair_relations':
        return obj(requirements_sha256=txt(64),plan_sha256=txt(64),critique_sha256=txt(64),
                   plan_updates=PLAN_PATCH,updates=arr(requirement_schema,MAX_REQUIREMENTS),
                   mappings=arr(MAPPING,96,1),dispositions=arr(DISPOSITION,40))
    raise ValueError('relation_tool_unknown')


def sources(spec):
    """Only normal specification/rules; method docs never become business authority.

    CatalogSource/CaseSource and KnowledgeCatalog enforce permission, current
    snapshot and source immutability before execution. This validates the normal
    rules' declared provenance inside that frozen source, not access authority.
    """
    result={}
    def add(identifier,text,kind,version):
        if identifier in result:raise ValueError('relation_business_basis_ambiguous')
        shape(identifier,IDENT)
        if not isinstance(text,str) or not text.strip():raise ValueError('relation_source_text_missing')
        result[identifier]={'source_id':identifier,'source_kind':kind,'source_version':version,
            'text':text,'text_sha256':digest(text),'specification_sha256':digest(spec)}
    for c in spec['clauses']:add(c['id'],c['text'],'specification_clause',spec.get('version'))
    rules=spec.get('confirmed_business_reference')
    if rules is not None:
        if rules.get('classification')!='synthetic_business_rule' or spec.get('business_reference_provenance',{}).get('source_sha256')!=digest(rules):
            raise ValueError('relation_business_basis_unverified')
        for f in rules.get('facts',[]):add(f['id'],f['text'],'normal_business_rule',rules.get('version'))
    return result


def bind_basis(basis,spec):
    shape(basis,BASIS);catalog=sources(spec);ids=basis['source_ids']
    if len(ids)!=len(set(ids)) or not set(ids)<=catalog.keys():raise ValueError('relation_basis_reference')
    return {'origin':'host_selected_source_binding','model_selection':copy.deepcopy(basis),
            'sources':[copy.deepcopy(catalog[i]) for i in ids],'semantic_acceptance':False}


def validate_plan(plan,spec,previous=None):
    shape(plan,PLAN);items=plan['operations']+plan['relations'];ids=[x['id'] for x in items]
    if len(ids)!=len(set(ids)):raise ValueError('relation_duplicate_item')
    bindings={x['id']:bind_basis(x['basis'],spec) for x in items}
    clauses={c['id'] for c in spec['clauses']};covered=set()
    for op in plan['operations']:
        refs=op['clause_refs']
        if len(refs)!=len(set(refs)) or not set(refs)<=clauses:raise ValueError('relation_clause_reference')
        covered.update(refs)
    if covered!=clauses:raise ValueError('relation_clause_coverage')
    ops={x['id'] for x in plan['operations']}
    for r in plan['relations']:
        if len(r['operation_ids'])!=len(set(r['operation_ids'])) or not set(r['operation_ids'])<=ops:
            raise ValueError('relation_operation_reference')
    if previous:
        for category in ('operations','relations'):
            if not {x['id'] for x in previous[category]}<={x['id'] for x in plan[category]}:
                raise ValueError('relation_plan_cannot_drop_items')
    return {'origin':'host_selected_source_binding','plan_sha256':digest(plan),'bindings':bindings,'formal_acceptance':False}


def bind_target(target,requirements):
    shape(target,TARGET);r=next((r for r in requirements if r['id']==target['requirement_id']),None)
    if r is None:raise ValueError('relation_target_missing')
    value=r[target['field']];index=target['index']
    if isinstance(value,list):
        if type(index) is not int or not 0<=index<len(value):raise ValueError('relation_pointer_index')
        text=value[index]
    else:
        if index is not None:raise ValueError('relation_pointer_scalar_index')
        text=value
    return dict(copy.deepcopy(target),quote=copy.deepcopy(text),requirement_version=r['version'],origin='host_selected_field_binding')


def validate_mappings(mappings,plan,requirements,*,complete):
    shape(mappings,arr(MAPPING,96));expected={x['id'] for k in ('operations','relations') for x in plan[k]}
    ids=[m['item_id'] for m in mappings]
    if len(ids)!=len(set(ids)) or not set(ids)<=expected or complete and set(ids)!=expected:
        raise ValueError('relation_mapping_coverage')
    bound=[]
    for m in mappings:
        targets=m['targets']
        if len({(t['requirement_id'],t['field'],t['index']) for t in targets})!=len(targets):raise ValueError('relation_pointer_duplicate')
        bound.append({'item_id':m['item_id'],'targets':[bind_target(t,requirements) for t in targets]})
    return {'mappings':bound,'plan_sha256':digest(plan),'requirements_sha256':digest(requirements),'formal_acceptance':False}


def bind_anchor(requirement_id,requirements):
    """Bind the chosen whole requirement without inventing missing content."""
    shape(requirement_id, IDENT)
    matches = [r for r in requirements if r['id'] == requirement_id]
    if len(matches) != 1:
        raise ValueError('relation_anchor_requirement_missing_or_ambiguous')
    requirement = matches[0]
    body = {k: v for k, v in requirement.items() if k != 'version'}
    if requirement.get('version') != digest(body):
        raise ValueError('relation_anchor_requirement_version_changed')
    return {'requirement_id': requirement_id, 'requirement_version': requirement['version'],
            'requirement_sha256': digest(requirement), 'requirement': copy.deepcopy(requirement),
            'origin': 'host_selected_requirement_anchor_binding'}


def validate_critique(critique,requirements,spec,*,reference_policy=LEGACY):
    validate_policy(reference_policy)
    shape(critique,critique_schema(reference_policy=reference_policy));ids=[x['id'] for x in critique['findings']]
    if len(ids)!=len(set(ids)):raise ValueError('relation_issue_duplicate')
    receipts=[]
    for issue in critique['findings']:
        anchors = issue['requirement_anchors'] if reference_policy == ANCHORED else []
        if reference_policy == ANCHORED:
            if len(anchors) != len(set(anchors)):
                raise ValueError('relation_anchor_duplicate')
            if len(anchors) + len(issue['requirement_targets']) > 8:
                raise ValueError('relation_issue_reference_count')
        if (not issue['requirement_targets'] and issue['kind'] not in {'missing_requirement','uncertain'}
                and not (reference_policy == ANCHORED and issue['kind'] == 'missing_relation' and anchors)):
            raise ValueError('relation_issue_reference_required')
        receipt = {'issue_id':issue['id'],'basis':bind_basis(issue['basis'],spec),
            'targets':[bind_target(t,requirements) for t in issue['requirement_targets']]}
        if reference_policy == ANCHORED:
            receipt['anchors'] = [bind_anchor(identifier, requirements) for identifier in anchors]
        receipts.append(receipt)
    result = {'findings':receipts,'requirements_sha256':digest(requirements),'formal_acceptance':False}
    if reference_policy == ANCHORED:
        result['reference_policy'] = reference_policy
    return result


def merge_repair_content(state,p,spec):
    reference_policy = policy_from_manifest(state['manifest'])
    if any(p[k]!=digest(state[v]) for k,v in [('requirements_sha256','requirements'),('plan_sha256','relation_plan'),('critique_sha256','relation_critique')]):
        raise ValueError('relation_stale_patch')
    if reference_policy == ANCHORED:
        critique_receipt = validate_critique(state['relation_critique'], state['requirements'], spec,
                                            reference_policy=reference_policy)
        if state.get('relation_critique_receipt') != critique_receipt:
            raise ValueError('relation_critique_receipt_changed')
    plan=copy.deepcopy(state['relation_plan'])
    for category in ('operations','relations'):
        patch=p['plan_updates'][category]
        if len({v['id'] for v in patch})!=len(patch):raise ValueError('relation_duplicate_plan_update')
        values={v['id']:v for v in plan[category]};values.update({v['id']:v for v in patch});plan[category]=list(values.values())
    basis_receipt=validate_plan(plan,spec,state['relation_plan'])
    updates=[DataRequirement.parse(r,{c['id'] for c in spec['clauses']}).record() for r in p['updates']]
    new={r['id']:r for r in updates};old={r['id']:r for r in state['requirements']}
    if len(new)!=len(updates):raise ValueError('relation_duplicate_update')
    merged=[new.get(r['id'],r) for r in state['requirements']]+[r for r in updates if r['id'] not in old]
    if not 1<=len(merged)<=MAX_REQUIREMENTS:raise ValueError('requirement_count')
    validate_revision(state['requirements'],merged);validate_scope(merged,state['manifest'].get('validation_scope'))
    if any(not set(r['dependencies'])<={v['id'] for v in merged} or r['id'] in r['dependencies'] for r in merged):raise ValueError('requirement_dependencies')
    return merged,plan,basis_receipt


def bind_dispositions(state,p,spec,merged,basis_receipt):
    new={r['id']:r for r in merged if r['id'] in {v['id'] for v in p['updates']}}
    old={r['id']:r for r in state['requirements']}
    issues={x['id']:x for x in state['relation_critique']['findings']};dispositions=p['dispositions'];shape(dispositions,arr(DISPOSITION,40))
    if len(dispositions)!=len(issues) or {x['issue_id'] for x in dispositions}!=set(issues):raise ValueError('relation_issue_disposition_missing')
    bound=[]
    for d in dispositions:
        affected=d['affected_requirement_ids'];basis=bind_basis(d['basis'],spec)
        if len(affected)!=len(set(affected)) or not set(affected)<={r['id'] for r in merged}:raise ValueError('relation_disposition_reference')
        if d['decision']=='accept' and (not affected or not any(k in new and new[k]!=old.get(k) for k in affected)):
            raise ValueError('relation_accepted_issue_without_change')
        bound.append({'issue_id':d['issue_id'],'basis':basis})
    return copy.deepcopy(dispositions),{'plan':basis_receipt,'dispositions':bound,'formal_acceptance':False}


def apply_repair(state,p,spec):
    # Retain historical validation order and receipts for all v2 requests.
    merged,plan,basis_receipt=merge_repair_content(state,p,spec)
    mapping=validate_mappings(p['mappings'],plan,merged,complete=True)
    dispositions,basis=bind_dispositions(state,p,spec,merged,basis_receipt)
    return merged,plan,mapping,dispositions,basis
