"""Public refine-reference diagnostics, not a replacement for host/tool checks.

The input Action still uses provider-visible evidence aliases. No source method
is invoked, and no hidden rows, field metadata or business answers are exposed.
All candidates must subsequently pass the unchanged full host validation.
"""
import copy

from ada.adapters.catalog import canonical
from ada.adapters.contract_repair import ContractError, RepairTarget, report_errors
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement
from ada.domain.reference_policy import ANCHORED, policy_from_manifest

# These remain authoritative execution-time checks, not falsely reported as
# covered by this limited pure diagnostic. In particular held recovery bindings
# may be empty; source identity evidence is checked before any owner/Docker call.
TOOL_EXECUTION_CHECKS = {
    'inspect_source': 'authorized_source_and_filter_fields',
    'profile_source': 'authorized_source_and_existing_nonempty_keys',
    'test_relationship': 'authorized_sources_and_existing_equal_length_keys',
    'align_plan': 'recovery_bindings_scoped_checks_inspection_and_reliable_identity',
    'owner_response': 'actor_scope_authorized_documents_and_approval_versions',
    'clarify_rules': 'authorized_scope_and_bounded_questions_before_owner',
}


def diagnose_readiness_references(action, state, specification, *, source=None):
    """Diagnose refine references from public inputs; never run tools or guess.

    Other tools retain their existing host and execution checks. An empty report
    means only that this diagnostic found no error in the fields it covers.
    """
    if policy_from_manifest(state.get('manifest', {})) != ANCHORED:
        return report_errors([])
    if not isinstance(action, Action) or action.tool != 'refine_requirements':
        return report_errors([])
    errors = []

    def terminal(path, code, message):
        errors.append(ContractError(path, code, message, 'global'))

    def reference(value, domain, path, code, message):
        domain = tuple(domain)
        if value in domain:
            return True
        if not domain:
            terminal(path, 'readiness_reference_domain_empty',
                     'No existing public value is available; a local replacement cannot create one.')
        elif isinstance(value, str) or value is None:
            errors.append(ContractError(path, code, message, 'reference',
                                        RepairTarget(path, 'reference', domain)))
        else:
            terminal(path, 'readiness_reference_type', 'The reference must be an existing public identifier.')
        return False

    def strings(value, path):
        if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
            terminal(path, 'readiness_reference_list', 'Expected the complete explicit list of string references.')
            return False
        return True

    try:
        canonical([vars(action), state, specification])
        p = copy.deepcopy(action.parameters)
        previous = state['requirements']
        clauses = tuple(c['id'] for c in specification['clauses'])
        from ada.state.reference_delivery import semantic_evidence
        evidence = state['evidence']
        public_evidence = semantic_evidence(state)
        known = {e['id']: e for e in evidence}
        aliases = {f'E{i + 1}': e['id'] for i, e in enumerate(public_evidence)}
        if len(known) != len(evidence) or len(clauses) != len(set(clauses)):
            raise ValueError
        if not isinstance(previous, list) or len({r['id'] for r in previous}) != len(previous):
            raise ValueError
        if not isinstance(p.get('requirements'), list):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        terminal(('parameters',), 'readiness_reference_context_not_safe',
                 'The complete frozen requirements, public specification and evidence identities are required.')
        return report_errors(errors)

    cited = set()
    citations_valid = strings(action.evidence_ids, ('evidence_ids',))
    if citations_valid:
        for i, ref in enumerate(action.evidence_ids):
            uid = aliases.get(ref, ref)
            if uid in known:
                cited.add(uid)
            else:
                citations_valid = False
                reference(ref, aliases, ('evidence_ids', i), 'readiness_unknown_evidence',
                          'Choose from all allocated public evidence aliases; no evidence is recommended.')

    updates = []
    definitions_valid = True
    for i, value in enumerate(p['requirements']):
        path = ('parameters', 'requirements', i)
        try:
            # Relax only source membership here; its complete normal domain is
            # checked explicitly below. No text/shape rule is replaced or guessed.
            refs = value['specification_refs']
            if not isinstance(refs, list) or any(not isinstance(v, str) for v in refs):
                raise ValueError
            parsed = DataRequirement.parse(value, set(refs)).record()
            updates.append(parsed)
        except (KeyError, TypeError, ValueError):
            definitions_valid = False
            terminal(path, 'readiness_requirement_contract',
                     'This complete requirement definition violates its public shape or field constraints.')
            continue
        for j, ref in enumerate(refs):
            reference(ref, clauses, path + ('specification_refs', j), 'readiness_unknown_clause',
                      'Choose from every normal specification clause; unchanged scope is rechecked by the full host.')
    if not definitions_valid:
        return report_errors(errors, skipped_checks=('readiness_merged_reference_domains:invalid_definitions',))

    update_ids = tuple(r['id'] for r in updates)
    if len(set(update_ids)) != len(update_ids):
        terminal(('parameters', 'requirements'), 'readiness_duplicate_updates',
                 'Submitted requirement identifiers must be unique; local edits cannot add or remove definitions.')
        return report_errors(errors, skipped_checks=('readiness_merged_reference_domains:duplicate_ids',))
    old = {r['id']: r for r in previous}
    merged_ids = tuple(dict.fromkeys((*old, *update_ids)))
    missing_deep = {r['id'] for r in previous if r['coverage'] == 'deep'} - set(update_ids)
    if missing_deep:
        terminal(('parameters', 'requirements'), 'readiness_deep_updates_missing',
                 'Every current deep requirement needs a complete submitted definition; local reference edits cannot add rows.')
    for i, requirement in enumerate(updates):
        path = ('parameters', 'requirements', i)
        domain = tuple(identifier for identifier in merged_ids if identifier != requirement['id'])
        for j, ref in enumerate(requirement['dependencies']):
            reference(ref, domain, path + ('dependencies', j), 'readiness_invalid_dependency',
                      'Choose from every final requirement identifier except this requirement itself.')
        prior = old.get(requirement['id'])
        if prior and prior['coverage'] == 'not_evaluated' and prior['version'] != requirement['version']:
            has_current_read = any(e['tool'] == 'read_requirement'
                and e['id'] in cited
                and e.get('observation', {}).get('requirement', {}).get('id') == prior['id']
                and e.get('observation', {}).get('requirement', {}).get('version') == prior['version']
                for e in evidence)
            if not has_current_read:
                terminal(path, 'readiness_revision_requires_current_full_definition',
                         'Changing a summarized requirement requires a cited read of its complete current version.')

    if state.get('manifest', {}).get('clause_requirement_review'):
        notes = p.get('condition_reviews')
        notes_path = ('parameters', 'condition_reviews')
        if not isinstance(notes, list):
            terminal(notes_path, 'readiness_condition_reviews_missing',
                     'One explicit condition-review row is required per submitted requirement.')
            return report_errors(errors)
        if len(notes) != len(updates):
            terminal(notes_path, 'readiness_condition_review_count',
                     'One existing condition-review row is required per submitted requirement; local edits cannot add or delete rows.')
        seen = set()
        for i, note in enumerate(notes):
            path = notes_path + (i,)
            if not isinstance(note, dict) or 'requirement_id' not in note or 'evidence_ids' not in note:
                terminal(path, 'readiness_condition_review_contract',
                         'The explicit review must include its requirement and evidence references.')
                continue
            rid = note['requirement_id']
            if isinstance(rid, str) and rid in seen:
                terminal(path + ('requirement_id',), 'readiness_condition_review_duplicate',
                         'Each submitted requirement has one distinct review row.')
            if isinstance(rid, str):
                seen.add(rid)
            reference(rid, update_ids, path + ('requirement_id',), 'readiness_unknown_review_requirement',
                      'Choose from all submitted requirement identifiers; complete review coverage is rechecked.')
            refs = note['evidence_ids']
            if not strings(refs, path + ('evidence_ids',)):
                continue
            if len(refs) != len({aliases.get(ref, ref) for ref in refs}):
                terminal(path + ('evidence_ids',), 'readiness_condition_evidence_duplicate',
                         'A condition review must not repeat its evidence reference.')
            if not citations_valid:
                terminal(path + ('evidence_ids',), 'readiness_condition_evidence_depends_on_citations',
                         'The allowed review evidence depends on unresolved top-level evidence selections.')
                continue
            public_domain = tuple(alias for alias, uid in aliases.items() if uid in cited)
            resolved = []
            refs_valid = True
            for j, ref in enumerate(refs):
                uid = aliases.get(ref, ref)
                if uid in known and uid in cited:
                    resolved.append(uid)
                else:
                    refs_valid = False
                    reference(ref, public_domain, path + ('evidence_ids', j),
                              'readiness_uncited_condition_evidence',
                              'Choose from every public evidence alias already selected by this action.')
            if refs_valid and not any(known[uid]['tool'] in
                    {'discover_sources', 'inspect_source', 'profile_source', 'test_relationship'} for uid in resolved):
                terminal(path + ('evidence_ids',), 'readiness_condition_investigation_required',
                         'An investigated condition review must cite an actual discovery or investigation observation.')
    return report_errors(errors)
