"""Structural checks for model self-review; never independent semantic acceptance."""
from copy import deepcopy

from ada.adapters.catalog import canonical
from ada.domain.readiness import (CONDITION_REVIEW_MODES, COUNTEREXAMPLE_CHECKS,
                                 COUNTEREXAMPLE_REVIEW_MODES, HOST_DISPOSITION_REVIEW_MODES,
                                 MAX_REQUIREMENTS, condition_review_check_limit, validate_revision)


def review_clause(specification, reviewed):
    clauses = specification['clauses']
    if reviewed != [c['id'] for c in clauses[:len(reviewed)]] or len(reviewed) >= len(clauses):
        raise ValueError('requirement_review_cursor')
    return clauses[len(reviewed)]


def merge_clause_review(specification, reviewed, previous, updates):
    clause = review_clause(specification, reviewed)['id']
    old = {r['id']: r for r in previous}
    selected = {r['id'] for r in previous if r['specification_refs'] == [clause]}
    ids = [r['id'] for r in updates]
    if not selected <= set(ids) or len(set(ids)) != len(ids):
        raise ValueError('requirement_review_incomplete')
    if any(r['specification_refs'] != [clause] or r['id'] in old and r['id'] not in selected for r in updates):
        raise ValueError('requirement_review_outside_clause')
    changed = {r['id']: r for r in updates}
    merged = [changed.get(r['id'], r) for r in previous] + [r for r in updates if r['id'] not in old]
    if len(merged) > MAX_REQUIREMENTS:
        raise ValueError('requirement_count')
    validate_revision(previous, merged)
    return merged, reviewed + [clause]


def validate_condition_reviews(notes, previous, updates, evidence, cited, *, investigated=False, review_mode='legacy'):
    """Require explicit dispositions and real references, without judging their meaning."""
    if review_mode not in CONDITION_REVIEW_MODES:
        raise ValueError('condition_review_mode_unknown')
    host_disposition = review_mode in HOST_DISPOSITION_REVIEW_MODES
    fields = {'requirement_id', 'challenge', 'disposition', 'rationale', 'evidence_ids'}
    if review_mode in COUNTEREXAMPLE_REVIEW_MODES:
        fields = (fields-{'challenge'}) | set(COUNTEREXAMPLE_CHECKS)
    if host_disposition:
        fields.remove('disposition')
    if not isinstance(notes, list) or len(notes) != len(updates):
        raise ValueError('condition_review_incomplete')
    old = {r['id']: r for r in previous}
    new = {r['id']: r for r in updates}
    known = {e['id']: e for e in evidence}
    seen = set()
    reviews = [] if host_disposition else notes
    for note in notes:
        if not isinstance(note, dict) or set(note) != fields:
            raise ValueError('condition_review_contract')
        rid = note['requirement_id']
        if not isinstance(rid, str) or rid not in new or rid in seen:
            raise ValueError('condition_review_reference')
        seen.add(rid)
        if host_disposition:
            expected = 'added' if rid not in old else 'retained' if canonical(old[rid]) == canonical(new[rid]) else 'revised'
        else:
            expected = 'added' if rid not in old else 'retained' if old[rid] == new[rid] else 'revised'
        if not host_disposition and note['disposition'] != expected:
            raise ValueError('condition_review_disposition')
        texts = ('challenge', 'rationale') if review_mode=='legacy' else ('rationale',)
        if any(not isinstance(note[k], str) or not 1 <= len(note[k]) <= 800 for k in texts):
            raise ValueError('condition_review_text')
        if review_mode in COUNTEREXAMPLE_REVIEW_MODES and any(
                not isinstance(note[k], str) or not note[k].strip() or len(note[k]) > condition_review_check_limit(review_mode)
                for k in COUNTEREXAMPLE_CHECKS):
            raise ValueError('condition_review_text')
        refs = note['evidence_ids']
        if (not isinstance(refs, list) or any(not isinstance(x, str) for x in refs)
                or len(refs) > 20 or len(set(refs)) != len(refs)
                or not set(refs) <= set(cited) or not set(refs) <= set(known)):
            raise ValueError('condition_review_evidence')
        if investigated and not any(known[x]['tool'] in {'discover_sources', 'inspect_source', 'profile_source', 'test_relationship'} for x in refs):
            raise ValueError('condition_review_investigation_required')
        if host_disposition:
            reviews.append(dict(deepcopy(note), disposition=expected, disposition_origin='host'))
    return {'reviews': reviews, 'candidate_self_review': True, 'semantic_acceptance': False,
            'previous_versions': {r['id']: r['version'] for r in previous if r['id'] in new},
            'reviewed_versions': {r['id']: r['version'] for r in updates}}
