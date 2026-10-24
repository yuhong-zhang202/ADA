"""Native constraints for explicit normal-source selections and field pointers."""
import copy
from ada.adapters.cloud import ModelCallError
from ada.domain import relation_contract_v2 as c
from ada.domain.requirement_drafting import clause_capacity

INSTRUCTIONS={
 'relation_plan': 'Derive an operation and relationship plan for EVERY normal specification clause. Separate input facts from target-agent computed outcomes; reason about applicable quantities, units, timing, conditions and alternatives. Each operation has clause_refs for the clauses it covers, separately from basis.source_ids identifying its actual normal authorities. Across operations cover every clause; one operation may cover several. Choose all source IDs yourself; the host binds exact full source text, never infers a missing source or the semantic relevance. Normal rules may justify any operation without replacing clause_refs. Method material is guidance, not authority. Unique IDs across operations/relations; relationship operation_ids must exist. Unknown rules remain unknown.',
 'relation_draft': 'Draft complete requirements ONLY for current_clause; max new count is current_clause_requirement_limit, reserving room for every later clause. Never rewrite existing IDs. Requirements must contain actual quantities/timing/dependencies needed by the task, not just mapping links. Dependencies may reference existing or newly supplied IDs only, never self. Map plan items to explicit final fields using requirement_id, field, index. Scalars require null index; lists require a zero-based integer index into a nonempty item. Partial mappings may wait until global repair. If you resubmit a mapping item, submit its complete target list. The host copies exact selected text; it does not choose targets or judge semantic coverage.',
 'relation_critique': 'Independently derive all necessary inputs and relationships from the complete normal specification and ALL candidate definitions. No prior operation plan or self-review is available. Find grounded omissions, unjustified prerequisites, branch errors or uncertainty; do not demand favorable business outcomes or invent findings. Select normal authority using basis.source_ids. Select exact candidate fields using requirement_targets with requirement_id, field and index (null for scalar, integer for list). missing_relation and unsupported_condition require at least one candidate target; missing_requirement and uncertain may have none. An entirely missing requirement must not require an invented target. Empty findings are allowed with coverage_note. IDs must be unique. This is fallible critique, not acceptance.',
 'relation_repair': 'Compare the complete normal specification, critique and final definitions once; correct or retain with normal authority. Explicit upserts preserve omitted requirements and plan items. Never drop existing IDs, change existing specification_refs or coverage, or shrink scope; additions allowed. Return a complete mapping for EVERY operation/relation, including retained items, pointing to the merged FINAL definitions, not old text. Every target is your explicit selection; scalar index null, list index integer. The host binds exact current text/version without guessing displaced targets. Give exactly one disposition for every finding. accept requires an actual change in an identified affected requirement; reject_with_basis requires normal authority; unresolved stays unresolved. Full mapping and changed bytes do not prove semantic repair. Check for newly introduced errors. Do not sign PASS/FIXED or fabricate data BLOCKED.'}


def draft_limit(envelope):
    s=envelope['state'];clauses=envelope['specification']['clauses']
    ids=[x['id'] for x in clauses]
    if len(ids)!=len(set(ids)) or s['current_clause']['id'] not in ids:raise ModelCallError('relation_current_clause_unknown')
    index=ids.index(s['current_clause']['id'])
    expected=clause_capacity(envelope['specification'],ids[:index],s['requirements'])
    if s.get('current_clause_requirement_limit')!=expected:raise ModelCallError('relation_draft_limit_changed')
    if expected<1:raise ModelCallError('relation_draft_capacity_exhausted')
    return expected


def schema(envelope):
    from ada.adapters.relation_reasoning import requirement_shape
    s=envelope['state'];phase=s['phase'];tool=c.PHASE_TO_TOOL[phase]
    requirement=requirement_shape(envelope)
    p=copy.deepcopy(c.parameters_schema(tool,requirement))
    sources=list(c.sources(envelope['specification']));clauses=[x['id'] for x in envelope['specification']['clauses']]
    def bind(node):
        if not isinstance(node,dict):return
        props=node.get('properties',{})
        if set(props)=={'requirement_id','field','index'}:
            # Express the existing host rule jointly, rather than allowing every
            # field with either index type. Never choose an item for the model.
            variants=[]
            for field_type,index_schema in (
                    ('string',{'type':'null'}),
                    ('array',{'type':'integer','minimum':0,'maximum':19})):
                fields=[f for f in props['field']['enum'] if requirement['properties'][f]['type']==field_type]
                if fields:
                    variant=copy.deepcopy(node)
                    variant['properties']['field']={'enum':fields}
                    variant['properties']['index']=index_schema
                    variants.append(variant)
            covered={f for v in variants for f in v['properties']['field']['enum']}
            if covered!=set(props['field']['enum']):raise ModelCallError('relation_pointer_field_type_unknown')
            node.clear();node['anyOf']=variants
            return
        if set(props)=={'source_ids'}:props['source_ids']['items']={'enum':sources}
        if 'clause_refs' in props:props['clause_refs']['items']={'enum':clauses}
        for child in node.values():
            if isinstance(child,dict):bind(child)
            elif isinstance(child,list):
                for item in child:bind(item)
    bind(p)
    for key in ('requirements_sha256','plan_sha256','critique_sha256'):
        if key in p['properties']:p['properties'][key]={'enum':[s[key]]}
    if phase=='relation_draft':
        p['properties']['requirements']['maxItems']=draft_limit(envelope)
        plan=s['relation_plan']
        p['properties']['mappings']['items']['properties']['item_id']={'enum':[x['id'] for k in ('operations','relations') for x in plan[k]]}
    if phase=='relation_critique':
        field=p['properties']['critique']['properties']['findings'];base=field['items']
        optional=copy.deepcopy(base);required=copy.deepcopy(base)
        optional['properties']['kind']={'enum':['missing_requirement','uncertain']}
        required['properties']['kind']={'enum':['missing_relation','unsupported_condition']}
        required['properties']['requirement_targets']['minItems']=1
        field['items']={'anyOf':[optional,required]}
    if phase=='relation_repair':
        issues=s['relation_critique']['findings'];d=p['properties']['dispositions']
        d['minItems']=d['maxItems']=len(issues)
        if issues:d['items']['properties']['issue_id']={'enum':[x['id'] for x in issues]}
    return {'type':'json_schema','json_schema':{'name':'ada_relation_action_v2','strict':True,
        'schema':c.obj(reason=c.txt(600),evidence_ids=c.arr(c.txt(),0),tool={'enum':[tool]},parameters=p)}}
