"""Public cross-object reference diagnostics for a detached v2 repair candidate.

No value is repaired here. Domains contain every admissible current identifier,
including legal upserts. Ambiguous identities, missing rows and checks that
depend on an unresolved selection produce a terminal (unmasked) error. The
original domain validator remains authoritative after any model correction.
"""
from __future__ import annotations

import copy

from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import ContractError, RepairTarget, report_errors
from ada.adapters.relation_reasoning import requirement_shape
from ada.domain import relation_contract_v2 as contract
from ada.domain import relation_staging as staged
from ada.domain.readiness import DataRequirement, MAX_REQUIREMENTS, validate_revision, validate_scope
from ada.domain.reference_policy import LEGACY, ANCHORED, policy_from_manifest


def _relaxed_reference_shape():
    """Keep business definitions/containers exact; defer existing reference values."""
    schema = copy.deepcopy(contract.parameters_schema('repair_relations', requirement_shape()))
    text = {'type': 'string', 'minLength': 1, 'maxLength': 300}
    p = schema['properties']
    p['plan_updates']['properties']['relations']['items']['properties']['operation_ids']['items'] = text
    mapping = p['mappings']['items']['properties']
    mapping['item_id'] = text
    target = mapping['targets']['items']['properties']
    target['requirement_id'] = text
    target['field'] = text
    target['index'] = {'type': ['integer', 'null'], 'minimum': -(2**53-1), 'maximum': 2**53-1}
    p['updates']['items']['properties']['dependencies']['items'] = text
    disposition = p['dispositions']['items']['properties']
    disposition['issue_id'] = text
    disposition['affected_requirement_ids']['items'] = text
    return schema


def _records(values, specification):
    clauses = {c['id'] for c in specification['clauses']}
    result = []
    for value in values:
        body = {k: v for k, v in value.items() if k != 'version'}
        parsed = DataRequirement.parse(body, clauses).record()
        contract.shape(body, requirement_shape())
        if value != parsed:
            raise ValueError('frozen_requirement_record_changed')
        result.append(parsed)
    if not 1 <= len(result) <= MAX_REQUIREMENTS or len({r['id'] for r in result}) != len(result):
        raise ValueError('frozen_requirement_identity_ambiguous')
    ids = {r['id'] for r in result}
    if any(not set(r['dependencies']) <= ids or r['id'] in r['dependencies'] for r in result):
        raise ValueError('frozen_requirement_dependencies_invalid')
    return result


def _merge(old, updates):
    if len({v['id'] for v in updates}) != len(updates):
        raise ValueError('duplicate_upsert_identity')
    by_id = {v['id']: v for v in old}
    by_id.update({v['id']: v for v in updates})
    return list(by_id.values())


def _distinct_selection_exists(domains):
    # A mapping has at most eight targets. Check the finite cardinality bound
    # for every subset (at most 255); never select or recommend an assignment.
    # A subset with fewer available tuples than targets cannot become unique.
    for mask in range(1, 1 << len(domains)):
        selected = [domain for i, domain in enumerate(domains) if mask & (1 << i)]
        if len(set().union(*selected)) < len(selected):
            return False
    return True


def diagnose_repair_references(parameters, state, specification, *, path_prefix=('parameters',)):
    """Return an ErrorReport for full host ``repair_relations`` parameters.

    Hash fields have already been restored by thin expansion. Paths refer to the
    corresponding wire business fields. Callers must still run phase/permission
    gates and the complete original host validator, including after correction.
    This validates declared contracts and references, never business necessity.
    """
    if (isinstance(state,dict) and isinstance(state.get('manifest'),dict)
            and 'reference_policy' in state['manifest']
            and policy_from_manifest(state['manifest'])==ANCHORED):
        return _diagnose_anchored('repair_relations',parameters,state,specification,path_prefix)
    errors = []
    skipped = []

    def terminal(code, rule, path=path_prefix):
        errors.append(ContractError(path, code, rule, 'global'))

    def reference(value, domain, path, code, rule):
        domain = tuple(domain)
        if value in domain:
            return True
        if not domain:
            terminal('reference_domain_empty', 'No existing value is available for this reference.', path)
        else:
            errors.append(ContractError(path, code, rule, 'reference',
                                        RepairTarget(path, 'reference', domain)))
        return False

    def unique(values, code, path):
        if len(values) != len(set(values)):
            terminal(code, 'Duplicate references cannot be corrected by adding or deleting rows.', path)

    try:
        if (not isinstance(path_prefix, tuple) or not path_prefix
                or state.get('phase') != 'relation_repair'
                or state.get('manifest', {}).get('relation_reasoning') != contract.VERSION):
            raise ValueError('relation_repair_context_required')
        # Detach every object and reject non-JSON values before deriving domains.
        canonical([parameters, state, specification])
        p, frozen, spec = copy.deepcopy((parameters, state, specification))
        contract.shape(p, _relaxed_reference_shape())
        old_requirements = _records(frozen['requirements'], spec)
        old_plan = frozen['relation_plan']
        contract.validate_plan(old_plan, spec)
        contract.validate_critique(frozen['relation_critique'], old_requirements, spec)
        if any(p[k] != digest(frozen[v]) for k, v in (
                ('requirements_sha256', 'requirements'), ('plan_sha256', 'relation_plan'),
                ('critique_sha256', 'relation_critique'))):
            raise ValueError('frozen_repair_hash_changed')
        plan = {kind: _merge(old_plan[kind], p['plan_updates'][kind])
                for kind in ('operations', 'relations')}
        ids = [v['id'] for kind in ('operations', 'relations') for v in plan[kind]]
        if (not 1 <= len(plan['operations']) <= 32 or len(plan['relations']) > 64
                or len(set(ids)) != len(ids)):
            raise ValueError('merged_plan_identity_or_count_invalid')
        # Original non-reference checks remain independent of operation links.
        contract.sources(spec)
        clause_ids = {c['id'] for c in spec['clauses']}
        covered = set()
        for op in plan['operations']:
            contract.shape(op, contract.OPERATION)
            contract.bind_basis(op['basis'], spec)
            refs = op['clause_refs']
            if len(refs) != len(set(refs)) or not set(refs) <= clause_ids:
                raise ValueError('plan_clause_reference_invalid')
            covered.update(refs)
        if covered != clause_ids:
            raise ValueError('plan_clause_coverage_missing')
        relation_schema = copy.deepcopy(contract.RELATION)
        relation_schema['properties']['operation_ids']['items'] = {'type': 'string', 'minLength': 1, 'maxLength': 300}
        for relation in plan['relations']:
            contract.shape(relation, relation_schema)
            contract.bind_basis(relation['basis'], spec)
        updates = [DataRequirement.parse(v, clause_ids).record() for v in p['updates']]
        requirements = _merge(old_requirements, updates)
        if not 1 <= len(requirements) <= MAX_REQUIREMENTS:
            raise ValueError('merged_requirement_count_invalid')
        validate_revision(old_requirements, requirements)
        validate_scope(requirements, frozen['manifest'].get('validation_scope'))
        for disposition in p['dispositions']:
            contract.bind_basis(disposition['basis'], spec)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        terminal('reference_context_not_safe',
                 'The frozen context, complete definitions, source basis, hashes or merged identities are invalid; no reference edit is authorized.')
        return report_errors(errors)

    operation_ids = tuple(v['id'] for v in plan['operations'])
    requirement_ids = tuple(v['id'] for v in requirements)
    by_requirement = {r['id']: r for r in requirements}
    finding_ids = tuple(v['id'] for v in frozen['relation_critique']['findings'])
    mapping_ids = [v['item_id'] for v in p['mappings']]
    if len(mapping_ids) != len(ids):
        terminal('mapping_rows_missing_or_extra',
                 'A complete final mapping needs exactly one existing row per merged plan item; reference edits cannot add or delete rows.')
    unique(mapping_ids, 'mapping_reference_duplicate', path_prefix + ('mappings',))
    for i, mapping in enumerate(p['mappings']):
        location = path_prefix + ('mappings', i)
        reference(mapping['item_id'], ids, location + ('item_id',), 'unknown_mapping_item_id',
                  'Choose an identifier from the entire merged plan; preserve every row. The host rechecks exact coverage and uniqueness.')
        unique([(t['requirement_id'], t['field'], t['index']) for t in mapping['targets']],
               'mapping_target_duplicate', location + ('targets',))
        possible_targets = []
        for j, target in enumerate(mapping['targets']):
            path = location + ('targets', j)
            rid, field, index = target['requirement_id'], target['field'], target['index']
            known = reference(rid, requirement_ids, path + ('requirement_id',), 'unknown_target_requirement',
                              'Choose from all merged final requirement identifiers; no identifier is recommended.')
            selected = [by_requirement[rid]] if known else requirements
            if field not in contract.old.FIELDS:
                reference(field, tuple(sorted(contract.old.FIELDS)), path + ('field',), 'unknown_target_field',
                          'Choose a public requirement field. Its value and index must be revalidated against the selected requirement.')
                terminal('target_index_depends_on_unknown_field',
                         'The index cannot be validated until its field is known; no dependent edit is authorized.', path)
                skipped.append('target_index:unknown_field')
                continue
            domains = [tuple(range(len(r[field]))) if isinstance(r[field], list) else (None,) for r in selected]
            if not known:
                # Do not narrow the complete requirement domain to make one
                # current field/index fit. It must work for every possible ID.
                if not all(index in domain for domain in domains):
                    terminal('target_index_depends_on_unknown_requirement',
                             'This fixed field/index is not valid for every requirement in the full public domain; the unresolved dependency prevents a safe local correction.', path)
                    skipped.append('target_index:unknown_requirement')
                else:
                    possible_targets.append({(r['id'], field, index) for r in selected})
                continue
            reference(index, domains[0], path + ('index',), 'invalid_target_index',
                      'Use any index in the complete current field range, or null for a scalar. Empty fields have no valid index.')
            possible_targets.append({(rid, field, i) for i in ((index,) if index in domains[0] else domains[0])})
        if (len(possible_targets) == len(mapping['targets'])
                and not _distinct_selection_exists(possible_targets)):
            terminal('mapping_targets_have_no_distinct_selection',
                     'The existing target rows cannot all select distinct tuples from their complete public domains; a local reference edit cannot satisfy uniqueness.', location + ('targets',))

    for i, relation in enumerate(p['plan_updates']['relations']):
        path = path_prefix + ('plan_updates', 'relations', i, 'operation_ids')
        unique(relation['operation_ids'], 'operation_reference_duplicate', path)
        if len(relation['operation_ids']) > len(operation_ids):
            terminal('operation_references_have_no_distinct_selection',
                     'There are more existing reference slots than merged operation identifiers; every local replacement would duplicate an identifier.', path)
        for j, value in enumerate(relation['operation_ids']):
            reference(value, operation_ids, path + (j,), 'unknown_operation_reference',
                      'Choose from all merged operation identifiers, including legal additions; the final relation remains subject to full validation.')

    for i, requirement in enumerate(p['updates']):
        domain = tuple(rid for rid in requirement_ids if rid != requirement['id'])
        for j, value in enumerate(requirement['dependencies']):
            reference(value, domain, path_prefix + ('updates', i, 'dependencies', j), 'invalid_requirement_dependency',
                      'Choose from all merged final requirements except this requirement itself; no new dependency row is created.')

    issue_ids = [d['issue_id'] for d in p['dispositions']]
    if len(issue_ids) != len(finding_ids):
        terminal('disposition_rows_missing_or_extra',
                 'Exactly one existing disposition row is required per frozen finding; reference edits cannot add or delete rows.')
    unique(issue_ids, 'disposition_issue_duplicate', path_prefix + ('dispositions',))
    old_by_id = {r['id']: r for r in old_requirements}
    changed = {r['id'] for r in updates if r != old_by_id.get(r['id'])}
    for i, disposition in enumerate(p['dispositions']):
        path = path_prefix + ('dispositions', i)
        reference(disposition['issue_id'], finding_ids, path + ('issue_id',), 'unknown_disposition_issue',
                  'Choose from all frozen finding identifiers; every finding must have exactly one final disposition.')
        affected = disposition['affected_requirement_ids']
        unique(affected, 'affected_requirement_duplicate', path + ('affected_requirement_ids',))
        if len(affected) > len(requirement_ids):
            terminal('affected_references_have_no_distinct_selection',
                     'There are more existing affected-reference slots than final requirement identifiers; every local replacement would duplicate an identifier.', path + ('affected_requirement_ids',))
        for j, value in enumerate(affected):
            reference(value, requirement_ids, path + ('affected_requirement_ids', j), 'unknown_affected_requirement',
                      'Choose from all merged final requirement identifiers; this does not prove that a definition changed.')
        if disposition['decision'] == 'accept' and not (set(affected) & changed):
            # An existing unknown slot can select a changed definition. Keep
            # the full domain; the final host check rejects unchanged choices.
            if not affected or not any(value not in by_requirement for value in affected) or not changed:
                terminal('accepted_issue_change_not_established',
                         'An accepted finding requires an actually changed affected definition; the existing references do not establish that invariant.', path)

    if not errors:
        try:
            contract.shape(p, contract.parameters_schema('repair_relations', requirement_shape()))
            contract.apply_repair(frozen, p, spec)
        except (ValueError, KeyError, TypeError):
            terminal('remaining_host_contract_failure',
                     'The complete original host contract rejected this candidate; no safe local reference correction was established.')
    return report_errors(errors, skipped_checks=skipped)


def diagnose_references(action, state, specification):
    """Versioned detached host diagnostics, never a permission or transition."""
    version=policy_from_manifest(state.get('manifest',{}))
    tool=action.tool if hasattr(action,'tool') else action['tool']
    parameters=action.parameters if hasattr(action,'parameters') else action['parameters']
    from ada.domain import source_obligations as sources
    if (state.get('manifest',{}).get(sources.KEY)==sources.POLICY
            and tool in {'plan_relations','critique_relations'}):
        key=sources.PLAN_KEY if tool=='plan_relations' else sources.REVIEW_KEY
        parameters=copy.deepcopy(parameters)
        if key not in parameters:
            return report_errors([ContractError(('parameters',key),'normal_source_rows_required',
                'Every normal source needs an explicit model assessment; none is inferred.', 'global')])
        rows=parameters.pop(key)
        try:
            sources.bind_rows(tool,rows,parameters,specification,state['requirements'])
        except ValueError as exc:
            error = ContractError(('parameters', key), 'normal_source_review_invalid', str(exc), 'global')
            from ada.adapters.relation_representation import KEY, SOURCE_ROLE_VERSIONS
            if (tool == 'plan_relations' and version == ANCHORED
                    and state['manifest'].get(KEY) in SOURCE_ROLE_VERSIONS
                    and str(exc) == 'normal_source_obligation_required'):
                # Role selection cannot repair independent defects in the frozen plan.
                plan_state = dict(state, manifest={k: v for k, v in state['manifest'].items() if k != sources.KEY})
                remaining = _diagnose_anchored(tool, parameters, plan_state, specification, ('parameters',))
                if remaining.total_errors or remaining.skipped_checks or remaining.truncated:
                    return report_errors([ContractError(('parameters', 'plan'), 'plan_link_repair_blocked',
                        'The frozen plan also fails independent host checks; source selection alone is insufficient.',
                        'global'), *remaining.errors], skipped_checks=remaining.skipped_checks)
            return report_errors([error])
        # New rows have been checked above. Diagnose the unchanged v3 portion
        # with its own contract; the actual transition still receives all rows.
        state=copy.deepcopy(state)
        state['manifest'].pop(sources.KEY)
    if tool=='select_relation_targets' and state.get('manifest',{}).get('relation_reasoning')==staged.VERSION:
        return _diagnose_slots(parameters,state,specification)
    if version==LEGACY:
        return (diagnose_repair_references(parameters,state,specification)
                if tool=='repair_relations' else report_errors([]))
    return _diagnose_anchored(tool,parameters,state,specification,('parameters',))


class _ReferenceDiagnostics:
    """Explicit checks derive paths from fields, never exception text."""
    def __init__(self):self.errors=[];self.skipped=[]

    def terminal(self,code,rule,path):
        self.errors.append(ContractError(path,code,rule,'global'))

    def reference(self,value,domain,path,code):
        domain=tuple(domain)
        if any(type(value) is type(item) and value==item for item in domain):return True
        if not domain:
            self.terminal('reference_domain_empty','This reference has no existing legal value; no local replacement is possible.',path)
        else:
            self.errors.append(ContractError(path,code,
                'Choose explicitly from the complete public domain; the full host contract is rechecked after correction.',
                'reference',RepairTarget(path,'reference',domain)))
        return False

    def unique(self,values,path,code):
        if len(values)!=len(set(values)):
            self.terminal(code,'Repeated selections cannot be silently removed or rewritten.',path)
            return False
        return True

    def references(self,values,domain,path,code,*,unique=True):
        if unique:self.unique(values,path,'duplicate_'+code)
        if unique and len(values)>len(domain):
            self.terminal('reference_selection_unsatisfiable',
                'There are more existing reference slots than distinct values in the complete public domain.',path)
        for i,value in enumerate(values):self.reference(value,domain,path+(i,),code)

    def targets(self,targets,requirements,path,*,unique=True):
        identifiers=tuple(r['id'] for r in requirements);by_id={r['id']:r for r in requirements}
        if unique:self.unique([(t['requirement_id'],t['field'],t['index']) for t in targets],path,'content_target_duplicate')
        possible=[]
        for index,target in enumerate(targets):
            location=path+(index,);rid,field,item=target['requirement_id'],target['field'],target['index']
            known=self.reference(rid,identifiers,location+('requirement_id',),'unknown_target_requirement')
            if field not in contract.old.FIELDS:
                self.reference(field,tuple(sorted(contract.old.FIELDS)),location+('field',),'unknown_target_field')
                self.terminal('target_index_depends_on_unknown_field',
                    'The supplied field does not determine a legal index domain.',location)
                self.skipped.append('target_index:unknown_field');continue
            selected=[by_id[rid]] if known else requirements
            domains=[tuple(range(len(r[field]))) if isinstance(r[field],list) else (None,) for r in selected]
            if not known:
                if not domains or not all(any(type(item) is type(v) and item==v for v in domain) for domain in domains):
                    self.terminal('target_index_depends_on_unknown_requirement',
                        'The fixed field/index does not work throughout the complete unresolved requirement domain.',location)
                    self.skipped.append('target_index:unknown_requirement')
                else:possible.append({(r['id'],field,item) for r in selected})
                continue
            valid=self.reference(item,domains[0],location+('index',),'invalid_target_index')
            possible.append({(rid,field,i) for i in ((item,) if valid else domains[0])})
        if unique and len(possible)==len(targets) and not _distinct_selection_exists(possible):
            self.terminal('content_targets_have_no_distinct_selection',
                'No distinct assignment exists for all current target rows in their complete public domains.',path)

    def report(self):return report_errors(self.errors,skipped_checks=self.skipped)


def _new_reference_shape(tool):
    schema=copy.deepcopy((staged if tool in {'revise_relation_content','select_relation_targets'} else contract)
        .parameters_schema(tool,requirement_shape(),reference_policy=ANCHORED))
    text={'type':'string','minLength':1,'maxLength':300}
    arrays={'source_ids','clause_refs','operation_ids','specification_refs','dependencies',
            'affected_requirement_ids','requirement_anchors'}
    def relax(node):
        if not isinstance(node,dict):return
        props=node.get('properties',{})
        for key in arrays & props.keys():props[key]['items']=copy.deepcopy(text)
        for key in ('item_id','issue_id','requirement_id'):
            if key in props:props[key]=copy.deepcopy(text)
        if set(props)=={'requirement_id','field','index'}:
            props['field']=copy.deepcopy(text)
            props['index']={'type':['integer','null'],'minimum':-(2**53-1),'maximum':2**53-1}
        for child in node.values():
            if isinstance(child,dict):relax(child)
            elif isinstance(child,list):
                for item in child:relax(item)
    relax(schema);return schema


def _diagnose_anchored(tool,parameters,state,specification,path):
    """All four stages share complete public domains and terminal global checks."""
    d=_ReferenceDiagnostics()
    try:
        if (not isinstance(path,tuple) or not path
                or state.get('manifest',{}).get('relation_reasoning') not in {contract.VERSION,staged.VERSION}
                or policy_from_manifest(state['manifest'])!=ANCHORED
                or (staged if state['manifest']['relation_reasoning']==staged.VERSION else contract).PHASE_TO_TOOL.get(state.get('phase'))!=tool):
            raise ValueError('reference_context_required')
        canonical([parameters,state,specification])
        p,frozen,spec=copy.deepcopy((parameters,state,specification))
        contract.shape(p,_new_reference_shape(tool))
        catalog=contract.sources(spec);sources=tuple(catalog)
        clauses=tuple(c['id'] for c in spec['clauses'])
        old_requirements=_records(frozen['requirements'],spec) if frozen['requirements'] else []
        if tool in {'draft_related_requirements','repair_relations','revise_relation_content'}:
            contract.validate_plan(frozen['relation_plan'],spec)
        if tool in {'repair_relations','revise_relation_content'}:
            receipt=contract.validate_critique(frozen['relation_critique'],old_requirements,spec,reference_policy=ANCHORED)
            if receipt!=frozen.get('relation_critique_receipt'):
                raise ValueError('frozen_critique_receipt_changed')
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
        d.terminal('reference_context_not_safe',
            'The complete shape, frozen definitions, source provenance or reference policy cannot be validated.',path)
        return d.report()

    def basis(item,location):
        d.references(item['basis']['source_ids'],sources,location+('basis','source_ids'),'unknown_source_reference')

    def plan_checks(plan,locations):
        ids=[item['id'] for kind in ('operations','relations') for item in plan[kind]]
        if not d.unique(ids,path+locations['container'],'plan_identity_duplicate'):return None
        if not 1<=len(plan['operations'])<=32 or len(plan['relations'])>64:
            d.terminal('merged_plan_count_invalid','The complete plan exceeds its fixed row bounds.',path+locations['container'])
        op_ids=tuple(item['id'] for item in plan['operations']);covered=set();unresolved=False
        for kind in ('operations','relations'):
            for i,item in enumerate(plan[kind]):
                location=locations.get((kind,item['id']))
                if location is None:continue  # Unchanged frozen items were validated above.
                location=path+location;basis(item,location)
                if kind=='operations':
                    refs=item['clause_refs'];d.references(refs,clauses,location+('clause_refs',),'unknown_clause_reference')
                else:d.references(item['operation_ids'],op_ids,location+('operation_ids',),'unknown_operation_reference')
        for item in plan['operations']:
            covered.update(item['clause_refs']);unresolved|=not set(item['clause_refs'])<=set(clauses)
        if not unresolved and covered!=set(clauses):
            d.terminal('plan_clause_coverage_missing','The existing operations do not cover every normal clause; no row is added by diagnostics.',path+locations['container']+('operations',))
        return ids

    def parse_candidates(values,key):
        result=[]
        for i,body in enumerate(values):
            try:
                # Defer only supplied clause IDs. All business fields still use
                # the actual requirement parser and complete public shape.
                result.append(DataRequirement.parse(body,set(clauses)|set(body['specification_refs'])).record())
            except (ValueError,KeyError,TypeError):
                d.terminal('requirement_definition_invalid','The complete definition cannot be admitted by a reference-only edit.',path+(key,i))
        return result

    def mappings(values,plan,requirements,*,complete):
        ids=tuple(item['id'] for kind in ('operations','relations') for item in plan[kind])
        selected=[item['item_id'] for item in values]
        d.unique(selected,path+('mappings',),'mapping_reference_duplicate')
        if complete and len(selected)!=len(ids):
            d.terminal('mapping_rows_missing_or_extra','Exactly one mapping row per merged plan item is required.',path+('mappings',))
        for i,item in enumerate(values):
            d.reference(item['item_id'],ids,path+('mappings',i,'item_id'),'unknown_mapping_item_id')
            d.targets(item['targets'],requirements,path+('mappings',i,'targets'))

    if tool=='plan_relations':
        plan=p['plan'];locations={'container':('plan',)}
        locations.update({(kind,item['id']):('plan',kind,i) for kind in ('operations','relations') for i,item in enumerate(plan[kind])})
        plan_checks(plan,locations)
    elif tool=='draft_related_requirements':
        new=parse_candidates(p['requirements'],'requirements')
        if len(new)!=len(p['requirements']):return d.report()
        identifiers=[r['id'] for r in old_requirements+new]
        if not d.unique(identifiers,path+('requirements',),'requirement_identity_duplicate'):return d.report()
        if len(identifiers)>MAX_REQUIREMENTS:
            d.terminal('merged_requirement_count_invalid','The merged candidate exceeds the fixed requirement cap.',path+('requirements',))
        try:
            completed=frozen.get('drafted_clause_ids',[])
            from ada.domain.requirement_drafting import clause_capacity
            current=clauses[len(completed)]
            if len(new)>clause_capacity(spec,completed,old_requirements):
                d.terminal('draft_clause_capacity_exceeded','This batch does not reserve the required later-clause capacity.',path+('requirements',))
        except (ValueError,IndexError,TypeError):
            d.terminal('draft_clause_context_invalid','The frozen clause position or capacity is invalid.',path);return d.report()
        merged=old_requirements+new
        for i,item in enumerate(new):
            d.references(item['specification_refs'],(current,),path+('requirements',i,'specification_refs'),'invalid_draft_clause_reference')
            d.references(item['dependencies'],tuple(rid for rid in identifiers if rid!=item['id']),
                path+('requirements',i,'dependencies'),'invalid_requirement_dependency',unique=False)
            deep=(frozen['manifest'].get('validation_scope') or {}).get('deep_clause_ids',clauses)
            if item['coverage']!=('deep' if current in deep else 'not_evaluated'):
                d.terminal('draft_coverage_mismatch','Coverage must follow the authorized current clause.',path+('requirements',i,'coverage'))
        mappings(p['mappings'],frozen['relation_plan'],merged,complete=False)
    elif tool=='critique_relations':
        if p['requirements_sha256']!=digest(old_requirements):
            d.terminal('frozen_requirements_hash_changed','The critique must bind the exact frozen candidate.',path+('requirements_sha256',))
        findings=p['critique']['findings'];d.unique([f['id'] for f in findings],path+('critique','findings'),'finding_identity_duplicate')
        for i,item in enumerate(findings):
            location=path+('critique','findings',i);basis(item,location)
            anchors=item['requirement_anchors'];targets=item['requirement_targets']
            d.references(anchors,tuple(r['id'] for r in old_requirements),location+('requirement_anchors',),'unknown_requirement_anchor')
            d.targets(targets,old_requirements,location+('requirement_targets',),unique=False)
            if len(anchors)+len(targets)>8:
                d.terminal('finding_reference_limit','Anchors and content targets together may occupy at most eight rows.',location)
            if item['kind']=='missing_relation' and not anchors and not targets:
                d.terminal('missing_relation_reference_required','A missing relation needs a requirement anchor or actual content target.',location)
            if item['kind']=='unsupported_condition' and not targets:
                d.terminal('unsupported_condition_content_required','An unsupported condition needs actual content; an anchor cannot replace it.',location+('requirement_targets',))
    else:
        for key,value in (('requirements_sha256','requirements'),('plan_sha256','relation_plan'),('critique_sha256','relation_critique')):
            if p[key]!=digest(frozen[value]):
                d.terminal('frozen_repair_hash_changed','A repair must bind the exact frozen input.',path+(key,))
        try:
            plan={kind:_merge(frozen['relation_plan'][kind],p['plan_updates'][kind]) for kind in ('operations','relations')}
            new=parse_candidates(p['updates'],'updates')
            if len(new)!=len(p['updates']):return d.report()
            merged=_merge(old_requirements,new)
        except (ValueError,KeyError,TypeError):
            d.terminal('upsert_identity_duplicate','Upsert identities must be unambiguous.',path);return d.report()
        locations={'container':('plan_updates',)}
        locations.update({(kind,item['id']):('plan_updates',kind,i) for kind in ('operations','relations') for i,item in enumerate(p['plan_updates'][kind])})
        if plan_checks(plan,locations) is None:return d.report()
        identifiers=tuple(r['id'] for r in merged)
        if not 1<=len(merged)<=MAX_REQUIREMENTS:
            d.terminal('merged_requirement_count_invalid','The merged requirement count is outside its fixed bounds.',path+('updates',))
        for i,item in enumerate(new):
            d.references(item['specification_refs'],clauses,path+('updates',i,'specification_refs'),'unknown_clause_reference',unique=False)
            d.references(item['dependencies'],tuple(rid for rid in identifiers if rid!=item['id']),path+('updates',i,'dependencies'),'invalid_requirement_dependency',unique=False)
        try:validate_revision(old_requirements,merged);validate_scope(merged,frozen['manifest'].get('validation_scope'))
        except (ValueError,KeyError,TypeError):
            d.terminal('requirement_revision_scope_changed','Repair must preserve identities, prior coverage and all authorized deep clauses.',path+('updates',))
        if tool=='repair_relations':mappings(p['mappings'],plan,merged,complete=True)
        finding_ids=tuple(f['id'] for f in frozen['relation_critique']['findings'])
        dispositions=p['dispositions'];selected=[item['issue_id'] for item in dispositions]
        d.unique(selected,path+('dispositions',),'disposition_issue_duplicate')
        if len(selected)!=len(finding_ids):
            d.terminal('disposition_rows_missing_or_extra','Every frozen finding requires exactly one disposition row.',path+('dispositions',))
        old_by_id={r['id']:r for r in old_requirements};changed={r['id'] for r in new if r!=old_by_id.get(r['id'])}
        for i,item in enumerate(dispositions):
            location=path+('dispositions',i);basis(item,location)
            d.reference(item['issue_id'],finding_ids,location+('issue_id',),'unknown_disposition_issue')
            affected=item['affected_requirement_ids']
            d.references(affected,identifiers,location+('affected_requirement_ids',),'unknown_affected_requirement')
            if item['decision']=='accept' and not set(affected)&changed:
                if not affected or not changed or all(rid in identifiers for rid in affected):
                    d.terminal('accepted_issue_change_not_established','Acceptance needs an actually changed affected definition.',location)
    if not d.errors and not d.skipped:
        try:
            from ada.domain.contracts import Action
            from ada.state.relation_reasoning import apply
            apply(copy.deepcopy(frozen),Action(tool=tool,parameters=copy.deepcopy(p),
                  reason='Check complete public contract.',evidence_ids=[]),spec)
        except (ValueError,KeyError,TypeError,AttributeError):
            d.terminal('remaining_host_contract_failure','The complete authoritative host contract rejected this candidate.',path)
    return d.report()


def _diagnose_slots(parameters,state,specification):
    """Diagnose only explicit targets; slots cannot be inserted, removed or guessed."""
    d=_ReferenceDiagnostics();path=('parameters',)
    try:
        if (state.get('phase')!='relation_mapping'
                or policy_from_manifest(state['manifest'])!=ANCHORED):
            raise ValueError('slot_context_required')
        canonical([parameters,state,specification])
        p,frozen,spec=copy.deepcopy((parameters,state,specification))
        contract.shape(p,_new_reference_shape('select_relation_targets'))
        candidate=frozen['relation_staging']  # Validated at transition/checkpoint import.
        if p['staged_sha256']!=candidate['sha256']:
            raise ValueError('slot_binding_changed')
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
        d.terminal('reference_context_not_safe','The complete frozen candidate and binding must validate before any local edit.',path)
        return d.report()
    if len(p['selections'])!=len(candidate['slots']):
        d.terminal('mapping_slots_missing_or_extra','Every frozen slot needs exactly one selection list; no slot may be added or removed.',path+('selections',))
    for i,targets in enumerate(p['selections']):
        d.targets(targets,candidate['requirements'],path+('selections',i))
    if not d.errors and not d.skipped:
        try:staged.bind_selections(frozen,p,spec)
        except (ValueError,KeyError,TypeError,AttributeError):
            d.terminal('remaining_host_contract_failure','The complete authoritative slot contract rejected this selection.',path)
    return d.report()
