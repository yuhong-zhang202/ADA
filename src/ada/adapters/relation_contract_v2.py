"""Native constraints for explicit normal-source selections and field pointers."""
import copy
from ada.adapters.cloud import ModelCallError
from ada.domain import relation_contract_v2 as c
from ada.domain.requirement_drafting import clause_capacity
from ada.domain.reference_policy import LEGACY, ANCHORED, validate_policy

INSTRUCTIONS={
 'relation_plan': 'Derive an operation and relationship plan for EVERY normal specification clause. Separate input facts from target-agent computed outcomes; reason about applicable quantities, units, timing, conditions and alternatives. Each operation has clause_refs for the clauses it covers, separately from basis.source_ids identifying its actual normal authorities. Across operations cover every clause; one operation may cover several. Choose all source IDs yourself; the host binds exact full source text, never infers a missing source or the semantic relevance. Normal rules may justify any operation without replacing clause_refs. Method material is guidance, not authority. Unique IDs across operations/relations; relationship operation_ids must exist. Unknown rules remain unknown.',
 'relation_draft': 'Draft complete requirements ONLY for current_clause; max new count is current_clause_requirement_limit, reserving room for every later clause. Never rewrite existing IDs. Requirements must contain actual quantities/timing/dependencies needed by the task, not just mapping links. Dependencies may reference existing or newly supplied IDs only, never self. Map plan items to explicit final fields using requirement_id, field, index. Scalars require null index; lists require a zero-based integer index into a nonempty item. Partial mappings may wait until global repair. If you resubmit a mapping item, submit its complete target list. The host copies exact selected text; it does not choose targets or judge semantic coverage.',
 'relation_critique': 'Independently derive all necessary inputs and relationships from the complete normal specification and ALL candidate definitions. No prior operation plan or self-review is available. Find grounded omissions, unjustified prerequisites, branch errors or uncertainty; do not demand favorable business outcomes or invent findings. Select normal authority using basis.source_ids. Select exact candidate fields using requirement_targets with requirement_id, field and index (null for scalar, integer for list). missing_relation and unsupported_condition require at least one candidate target; missing_requirement and uncertain may have none. An entirely missing requirement must not require an invented target. Empty findings are allowed with coverage_note. IDs must be unique. This is fallible critique, not acceptance.',
 'relation_repair': 'Compare the complete normal specification, critique and final definitions once; correct or retain with normal authority. Explicit upserts preserve omitted requirements and plan items. Never drop existing IDs, change existing specification_refs or coverage, or shrink scope; additions allowed. Return a complete mapping for EVERY operation/relation, including retained items, pointing to the merged FINAL definitions, not old text. Every target is your explicit selection; scalar index null, list index integer. The host binds exact current text/version without guessing displaced targets. Give exactly one disposition for every finding. accept requires an actual change in an identified affected requirement; reject_with_basis requires normal authority; unresolved stays unresolved. Full mapping and changed bytes do not prove semantic repair. Check for newly introduced errors. Do not sign PASS/FIXED or fabricate data BLOCKED.'}

# Cross-output invariants cannot be expressed as static provider enums: these
# are public host rules, never business hints or evaluation answers.
COMMON_RULES = (' All text must contain a non-whitespace character. source_ids, clause_refs, '
    'operation_ids and affected_requirement_ids must have no duplicates. Requirement IDs, '
    'plan item IDs, mapping item IDs, finding IDs and disposition issue IDs must each be unique '
    'in their respective collections; operation and relation IDs share one namespace. '
    'A mapping must not repeat the same requirement_id/field/index target. Every list pointer '
    'must select an existing item, index strictly less than that final field length; empty lists '
    'cannot be targeted. IDs and pointers select actual supplied or newly generated objects, '
    'never future objects. No field values, references or positions will be guessed by the host.')
INSTRUCTIONS = {phase: text + COMMON_RULES for phase, text in INSTRUCTIONS.items()}
INSTRUCTIONS['relation_repair'] += (
    ' The merged candidate has at most 40 requirements, 32 operations and 64 relations. '
    'A new ID consumes one remaining slot; replacing an existing ID consumes none. '
    'Existing specification_refs are preserved as a set, and coverage is unchanged. '
    'New deep requirements may reference only clauses already covered by deep requirements. '
    'All dependencies must exist in the merged requirements and cannot refer to self. '
    'Every original finding has exactly one disposition, even when unresolved; all dispositions '
    'require normal basis. For accept, at least one affected ID must occur in updates and have '
    'an actually changed definition. Mappings cover the complete merged plan exactly once.')


def instructions_for_policy(version=LEGACY):
    """Keep every legacy prompt byte; new anchors require an explicit policy."""
    validate_policy(version)
    if version==LEGACY:return INSTRUCTIONS
    result=dict(INSTRUCTIONS)
    result['relation_critique']=(
        'Independently derive all necessary inputs and relationships from the complete normal specification and ALL candidate definitions. '
        'No prior operation plan or self-review is available. Find grounded omissions, unjustified prerequisites, branch errors or uncertainty; '
        'do not demand favorable business outcomes or invent findings. Select normal authority using basis.source_ids. '
        'Select existing requirements as a whole using requirement_anchors (their IDs), and actual existing content using requirement_targets '
        'with requirement_id, field and index (null for scalar, integer for a nonempty list). '
        'missing_relation requires at least one requirement anchor or valid content target. unsupported_condition requires at least one actual '
        'content target; anchors cannot replace the condition being questioned. missing_requirement and uncertain may have neither. '
        'An empty field has no valid content target; choose an anchor explicitly when referring to a whole requirement with missing content. '
        'The host never converts invalid pointers to anchors. Each finding has at most eight anchors plus targets combined; anchor IDs must be '
        'unique. An anchor and a content target may refer to the same requirement and each counts separately. Every supplied target must be '
        'valid even if a valid anchor is also present. Empty findings are allowed with coverage_note. IDs must be unique. '
        'This is fallible critique, not acceptance.' + COMMON_RULES)
    result['relation_repair'] += (
        ' Critique requirement_anchors identify complete frozen requirements; requirement_targets identify actual frozen content. '
        'Both were explicitly selected by the critic and bound to frozen versions. Recheck the original finding before deciding; '
        'an anchor does not establish that its criticism is correct.')
    return result


def _frozen_target_branches(node, requirements, requirement_schema):
    """Group only equal field/length domains; never form new valid triples."""
    ids=[r['id'] for r in requirements]
    if len(ids)!=len(set(ids)):
        raise ModelCallError('relation_frozen_requirement_identity_ambiguous')
    groups={}
    for record in requirements:
        shapes={}
        for field in node['properties']['field']['enum']:
            value=record[field];kind=requirement_schema['properties'][field]['type']
            if kind=='string' and isinstance(value,str):key=('string',None)
            elif kind=='array' and isinstance(value,list) and len(value)<=20:
                if not value:continue
                key=('array',len(value))
            else:raise ModelCallError('relation_frozen_pointer_field_shape')
            shapes.setdefault(key,[]).append(field)
        for (kind,length),fields in shapes.items():
            groups.setdefault((kind,length,tuple(fields)),[]).append(record['id'])
    variants=[]
    for (kind,length,fields),identifiers in groups.items():
        variant=copy.deepcopy(node)
        variant['properties']['requirement_id']={'enum':identifiers}
        variant['properties']['field']={'enum':list(fields)}
        variant['properties']['index']=({'type':'null'} if kind=='string'
            else {'type':'integer','minimum':0,'maximum':length-1})
        variants.append(variant)
    return variants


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
    reference_policy=validate_policy(s.get('reference_policy',LEGACY))
    requirement=requirement_shape(envelope)
    p=copy.deepcopy(c.parameters_schema(tool,requirement,reference_policy=reference_policy))
    sources=list(c.sources(envelope['specification']));clauses=[x['id'] for x in envelope['specification']['clauses']]
    def bind(node):
        if not isinstance(node,dict):return
        # Do not add a search-style regexp for free text. Provider decoders may
        # interpret pattern as a whole-string grammar (the live calibration
        # returned one character for every field constrained by bare \S).
        # Native length limits + explicit instructions remain; authoritative
        # host shape rejects whitespace-only text without changing the answer.
        props=node.get('properties',{})
        if set(props)=={'requirement_id','field','index'}:
            if phase=='relation_critique' and reference_policy==ANCHORED:
                variants=_frozen_target_branches(node,s['requirements'],requirement)
                if variants:
                    node.clear();node['anyOf']=variants
                # No candidate: the containing target array is maxItems=0.
                # Leave an ordinary unreachable item schema, never an empty
                # anyOf/enum, boolean items or a stripped `not` constraint.
                return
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
                    if phase=='relation_critique':
                        ids=[r['id'] for r in s['requirements']]
                        # Empty candidate: optional empty target lists remain legal.
                        variant['properties']['requirement_id']={'enum':ids} if ids else {'not':{}}
                        if field_type=='array' and ids:
                            # Critique targets are already frozen: bound their actual
                            # lengths without suggesting which condition to select.
                            limits=[];by_shape={}
                            for r in s['requirements']:
                                groups={}
                                for field in fields:groups.setdefault(len(r[field]),[]).append(field)
                                for length,names in groups.items():
                                    by_shape.setdefault((length,tuple(names)),[]).append(r['id'])
                            for (length,names),identifiers in by_shape.items():
                                limits.append({'if':{'properties':{
                                    'requirement_id':{'enum':identifiers},'field':{'enum':list(names)}}},
                                    'then':{'properties':{'index':{'maximum':length-1}}} if length else {'not':{}}})
                            variant['allOf']=limits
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
        old_ids=[r['id'] for r in s['requirements']]
        if old_ids:p['properties']['requirements']['items']['properties']['id']['not']={'enum':old_ids}
    if phase=='relation_critique':
        field=p['properties']['critique']['properties']['findings'];base=field['items']
        if reference_policy==ANCHORED:
            ids=[r['id'] for r in s['requirements']]
            anchors=base['properties']['requirement_anchors']
            if ids:anchors['items']={'enum':ids}
            else:
                anchors['maxItems']=0
                base['properties']['requirement_targets']['maxItems']=0
            optional=copy.deepcopy(base);unsupported=copy.deepcopy(base)
            missing_anchor=copy.deepcopy(base);missing_target=copy.deepcopy(base)
            optional['properties']['kind']={'enum':['missing_requirement','uncertain']}
            unsupported['properties']['kind']={'enum':['unsupported_condition']}
            unsupported['properties']['requirement_targets']['minItems']=1
            for variant in (missing_anchor,missing_target):variant['properties']['kind']={'enum':['missing_relation']}
            missing_anchor['properties']['requirement_anchors']['minItems']=1
            missing_target['properties']['requirement_targets']['minItems']=1
            field['items']={'anyOf':[optional,unsupported,missing_anchor,missing_target]}
        else:
            optional=copy.deepcopy(base);required=copy.deepcopy(base)
            optional['properties']['kind']={'enum':['missing_requirement','uncertain']}
            required['properties']['kind']={'enum':['missing_relation','unsupported_condition']}
            required['properties']['requirement_targets']['minItems']=1
            field['items']={'anyOf':[optional,required]}
    if phase=='relation_repair':
        issues=s['relation_critique']['findings'];d=p['properties']['dispositions']
        d['minItems']=d['maxItems']=len(issues)
        if issues:d['items']['properties']['issue_id']={'enum':[x['id'] for x in issues]}
        d['items']['allOf']=[{'if':{'properties':{'decision':{'const':'accept'}}},
            'then':{'properties':{'affected_requirement_ids':{'minItems':1}}}}]
        # Known immutable state is cheap to constrain. Cross-output uniqueness,
        # merged counts and actual changes remain explicit authoritative host checks.
        update=p['properties']['updates']['items']
        update['allOf']=[{'if':{'properties':{'id':{'const':r['id']}}},
            'then':{'properties':{'coverage':{'const':r['coverage']},
                'specification_refs':{'items':{'enum':r['specification_refs']}}}}}
            for r in s['requirements']]
        if not update['allOf']:update.pop('allOf')
    return {'type':'json_schema','json_schema':{'name':'ada_relation_action_v2','strict':True,
        'schema':c.obj(reason=c.txt(600),evidence_ids=c.arr(c.txt(),0),tool={'enum':[tool]},parameters=p)}}
