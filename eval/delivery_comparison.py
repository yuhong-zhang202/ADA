"""Evaluator-side aggregation only. Never imported by ADA runtime."""
from fractions import Fraction

UNITS = ('D-B','D-C','V1-C','V1-B','V2-B','V2-C','V1R-C','V1R-B')
POINTS = {'complete': Fraction(1), 'partial': Fraction(1, 2), 'missing': Fraction(0)}


def aggregate(rows):
    """Require all designated runs; propagate incomplete/unresolved, never drop them."""
    if len(rows) != 8 or {r['unit'] for r in rows} != set(UNITS):
        raise ValueError('exactly_eight_unique_designated_runs_required')
    results = {}
    for r in rows:
        unit = r['unit']
        expected = {f'K{i:02}' for i in range(1, 12 if unit.startswith('V2-') else 11)}
        criteria = r['criteria']
        if type(r['complete']) is not bool or type(r['material_errors']) is not int or r['material_errors'] < 0:
            raise ValueError('invalid_completion_or_errors')
        if r['complete']:
            if set(criteria) != expected or any(v not in {*POINTS, 'unresolved'} for v in criteria.values()):
                raise ValueError('complete_criterion_set_required')
            score = None if 'unresolved' in criteria.values() else sum(POINTS[v] for v in criteria.values()) / len(expected)
        else:
            # Partial candidates are not scored as completed outputs.
            if criteria:
                raise ValueError('incomplete_run_must_have_no_semantic_scores')
            score = None
        results[unit] = {'complete': r['complete'], 'score': score,
            'quality_pass': r['complete'] and score == 1 and r['material_errors'] == 0}
    def mean(values):
        return None if any(v is None for v in values) else sum(values) / len(values)
    arms = {}
    for arm in ('B', 'C'):
        cases = {'D': results[f'D-{arm}']['score'], 'V2': results[f'V2-{arm}']['score'],
            'V1': mean([results[f'V1-{arm}']['score'], results[f'V1R-{arm}']['score']])}
        units = [u for u in UNITS if u.endswith(arm)]
        arms[arm] = {'completion_count': sum(results[u]['complete'] for u in units),
            'completion_denominator': 4, 'case_scores': cases, 'score': mean(list(cases.values())),
            'quality_pass': all(results[u]['quality_pass'] for u in units)}
    def serial(value):
        if isinstance(value, Fraction): return float(value)
        if isinstance(value, dict): return {k: serial(v) for k,v in value.items()}
        return value
    return serial({'runs': results, 'arms': arms})
