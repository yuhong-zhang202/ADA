import pytest
from eval.delivery_comparison import aggregate, UNITS


def rows():
    return [{'unit': u, 'complete': True, 'material_errors': 0,
        'criteria': {f'K{i:02}': 'complete' for i in range(1,12 if u.startswith('V2-') else 11)}} for u in UNITS]


def test_case_weighting_normalizes_extra_item_and_averages_repeat_first():
    values = rows()
    for r in values:
        if r['unit'] == 'D-B': r['criteria'] = {k:'missing' for k in r['criteria']}
        if r['unit'] == 'V1R-B': r['criteria'] = {k:'partial' for k in r['criteria']}
    result = aggregate(values)
    assert result['arms']['B']['case_scores'] == {'D':0.0,'V1':0.75,'V2':1.0}
    assert result['arms']['B']['score'] == pytest.approx(1.75/3)
    assert not result['arms']['B']['quality_pass']
    assert result['arms']['C']['quality_pass']


def test_incomplete_and_disputed_never_disappear_from_denominator():
    values = rows(); values[0].update(complete=False, criteria={})
    values[2]['criteria']['K01'] = 'unresolved'
    result = aggregate(values)
    assert result['arms']['B']['completion_count'] == 3
    assert result['arms']['B']['completion_denominator'] == 4
    assert result['arms']['B']['score'] is None
    assert result['arms']['C']['case_scores']['V1'] is None
    assert result['arms']['C']['score'] is None
    assert not result['arms']['C']['quality_pass']


def test_no_missing_run_or_criterion_and_no_score_implies_pass():
    with pytest.raises(ValueError): aggregate(rows()[:-1])
    values=rows();values[0]['criteria'].pop('K02')
    with pytest.raises(ValueError):aggregate(values)
    values=rows();values[0]['material_errors']=1
    result=aggregate(values)
    assert result['arms']['B']['score']==1
    assert not result['arms']['B']['quality_pass']
