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
from ada.domain.readiness import DataRequirement, MAX_REQUIREMENTS, validate_revision, validate_scope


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
            # The original invariant cannot be discharged by an arbitrary guess
            # about which unknown affected ID the model will choose.
            if not affected or not any(value not in by_requirement for value in affected) or set(requirement_ids) != changed:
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
