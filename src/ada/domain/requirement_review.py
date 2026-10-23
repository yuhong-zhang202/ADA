"""Structural checks for model self-review; never independent semantic acceptance."""
from ada.domain.readiness import MAX_REQUIREMENTS, validate_revision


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


def validate_condition_reviews(notes, previous, updates, evidence, cited, *, investigated=False):
    """Require explicit dispositions and real references, without judging their meaning."""
    fields = {'requirement_id', 'challenge', 'disposition', 'rationale', 'evidence_ids'}
    if not isinstance(notes, list) or len(notes) != len(updates):
        raise ValueError('condition_review_incomplete')
    old = {r['id']: r for r in previous}
    new = {r['id']: r for r in updates}
    known = {e['id']: e for e in evidence}
    seen = set()
    for note in notes:
        if not isinstance(note, dict) or set(note) != fields:
            raise ValueError('condition_review_contract')
        rid = note['requirement_id']
        if not isinstance(rid, str) or rid not in new or rid in seen:
            raise ValueError('condition_review_reference')
        seen.add(rid)
        expected = 'added' if rid not in old else 'retained' if old[rid] == new[rid] else 'revised'
        if note['disposition'] != expected:
            raise ValueError('condition_review_disposition')
        if any(not isinstance(note[k], str) or not 1 <= len(note[k]) <= 800 for k in ('challenge', 'rationale')):
            raise ValueError('condition_review_text')
        refs = note['evidence_ids']
        if (not isinstance(refs, list) or any(not isinstance(x, str) for x in refs)
                or len(refs) > 20 or len(set(refs)) != len(refs)
                or not set(refs) <= set(cited) or not set(refs) <= set(known)):
            raise ValueError('condition_review_evidence')
        if investigated and not any(known[x]['tool'] in {'discover_sources', 'inspect_source', 'profile_source', 'test_relationship'} for x in refs):
            raise ValueError('condition_review_investigation_required')
    return {'reviews': notes, 'candidate_self_review': True, 'semantic_acceptance': False,
            'previous_versions': {r['id']: r['version'] for r in previous if r['id'] in new},
            'reviewed_versions': {r['id']: r['version'] for r in updates}}
