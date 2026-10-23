"""Bounded append-only drafting in specification order; no scenario-specific answers."""
from ada.domain.readiness import MAX_REQUIREMENTS


def clause_capacity(specification, completed, previous):
    return MAX_REQUIREMENTS-len(previous)-(len(specification['clauses'])-len(completed)-1)


def append_clause_batch(specification, scope, completed, previous, batch):
    clauses=[c['id'] for c in specification['clauses']]
    if not scope or len(set(clauses))!=len(clauses):raise ValueError('clause_drafting_scope_required')
    if completed!=clauses[:len(completed)] or len(completed)>=len(clauses):
        raise ValueError('clause_drafting_cursor')
    clause=clauses[len(completed)]
    expected='deep' if clause in scope['deep_clause_ids'] else 'not_evaluated'
    old_ids={r['id'] for r in previous}; new_ids=[r['id'] for r in batch]
    if not batch or len(set(new_ids))!=len(new_ids) or old_ids.intersection(new_ids):
        raise ValueError('clause_batch_must_add_new_ids')
    if any(r['specification_refs']!=[clause] or r['coverage']!=expected for r in batch):
        raise ValueError('clause_batch_scope')
    merged=previous+batch
    # Reserve at least one definition for each remaining clause, without dictating content.
    capacity=clause_capacity(specification,completed,previous)
    if len(batch)>capacity:raise ValueError('clause_batch_slots_exhausted:max_new='+str(capacity))
    ids={r['id'] for r in merged}
    if any(not set(r['dependencies'])<=ids or r['id'] in r['dependencies'] for r in batch):
        raise ValueError('clause_batch_dependency_unavailable')
    return merged,completed+[clause],len(completed)+1==len(clauses)
