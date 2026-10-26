"""Neutral representation tests; no business answers, provider or ledger."""
import copy

import pytest

from ada.adapters.catalog import digest
from ada.domain import mapping_representation as m


def target(number=0):
    return {'requirement_id': 'R-' + str(number), 'field': 'information', 'index': 0}


def row(item='OP-A', numbers=(0,)):
    return {'item_id': item, 'targets': [target(n) for n in numbers]}


def action(rows=None, tool='draft_related_requirements'):
    return {'tool': tool, 'reason': '中性表示测试，不判断业务。', 'evidence_ids': [],
            'parameters': {'mappings': [row()] if rows is None else rows,
                           'requirements': [{'neutral': 'unchanged'}]}}


def test_policy_must_come_from_explicit_valid_host_configuration():
    assert m.policy_from_manifest({}) == m.STRICT
    assert m.policy_from_manifest({'mapping_policy': m.GROUPED}) == m.GROUPED
    for value in (None, '', 'mapping-groups-v2', True, [], {}):
        with pytest.raises(ValueError, match='mapping_policy_unknown'):
            m.policy_from_manifest({'mapping_policy': value})
    with pytest.raises(ValueError, match='mapping_manifest_type'):
        m.policy_from_manifest(None)


def test_legacy_does_not_reinterpret_or_modify_duplicate_rows():
    original = action([row(), row()])
    result, receipt = m.normalize(original)
    assert result == original and result is not original and receipt is None
    result['parameters']['mappings'][0]['targets'][0]['index'] = 1
    assert original['parameters']['mappings'][0]['targets'][0]['index'] == 0


def test_nonmapping_tool_and_other_collections_are_not_normalized():
    original = action([row(), row()], tool='inspect_source')
    assert m.normalize(original, m.GROUPED) == (original, None)
    original = action([row('OP-A', (0,)), row('OP-A', (1,))])
    original['parameters']['requirements'] = [{'id':'DUP'}, {'id':'DUP'}]
    original['parameters']['plan_updates'] = {'operations':[{'id':'DUP'}, {'id':'DUP'}]}
    result, _ = m.normalize(original, m.GROUPED)
    for key in ('requirements', 'plan_updates'):
        assert result['parameters'][key] == original['parameters'][key]


@pytest.mark.parametrize('tool', sorted(m.TOOLS))
def test_interleaved_rows_preserve_every_choice_and_first_occurrence_order(tool):
    original = action([row('OP-B', (1,2)), row('OP-A', (3,)), row('OP-B', (4,))], tool)
    frozen = copy.deepcopy(original)
    result, receipt = m.normalize(original, m.GROUPED)
    expected = [row('OP-B', (1,2,4)), row('OP-A', (3,))]
    assert result['parameters']['mappings'] == expected and original == frozen
    assert receipt['positions'] == [
        {'raw_mapping_index':0,'canonical_mapping_index':0,'raw_target_count':2,'canonical_target_indices':[0,1]},
        {'raw_mapping_index':1,'canonical_mapping_index':1,'raw_target_count':1,'canonical_target_indices':[0]},
        {'raw_mapping_index':2,'canonical_mapping_index':0,'raw_target_count':1,'canonical_target_indices':[2]}]
    assert receipt['raw_action_sha256'] == digest(original)
    assert receipt['canonical_action_sha256'] == digest(result)
    assert receipt['raw_action_sha256'] != receipt['canonical_action_sha256']
    single, _ = m.normalize(action(expected, tool), m.GROUPED)
    assert single == result
    repeated, next_receipt = m.normalize(result, m.GROUPED)
    assert repeated == result and next_receipt['raw_action_sha256'] == next_receipt['canonical_action_sha256']
    assert m.verify_receipt(original, result, receipt, m.GROUPED)


@pytest.mark.parametrize('count', [1,8])
def test_grouped_target_boundary_preserves_all_targets(count):
    result, receipt = m.normalize(action([row(numbers=(i,)) for i in range(count)]), m.GROUPED)
    assert result['parameters']['mappings'] == [row(numbers=range(count))]
    assert receipt is not None and receipt['raw_mapping_count'] == count


def test_nine_targets_cannot_be_silently_trimmed_or_deduplicated():
    original = action([row(numbers=(i,)) for i in range(9)])
    frozen = copy.deepcopy(original)
    with pytest.raises(ValueError, match='mapping_group_target_limit'):
        m.normalize(original, m.GROUPED)
    assert original == frozen


@pytest.mark.parametrize('rows', [[row(numbers=(0,0))], [row(),row()]])
def test_duplicate_targets_remain_rejected_within_and_across_rows(rows):
    with pytest.raises(ValueError, match='mapping_group_duplicate_target'):
        m.normalize(action(rows), m.GROUPED)


def test_original_96_row_limit_applies_before_grouping():
    original = action([row('OP-'+str(i)) for i in range(96)])
    result, receipt = m.normalize(original, m.GROUPED)
    assert len(result['parameters']['mappings']) == receipt['raw_mapping_count'] == 96
    original['parameters']['mappings'].append(row('OP-0', (1,)))
    with pytest.raises(ValueError, match='mapping_wire_shape'):
        m.normalize(original, m.GROUPED)


@pytest.mark.parametrize('bad', [
    [], None, 'target', {'requirement_id':'R-A','field':'information','index':True},
    {'requirement_id':'R-A','field':'information','index':20},
    {'requirement_id':'R-A','field':'unknown_field','index':0},
    {'requirement_id':'R-A','field':'information','index':0,'extra':1},
])
def test_target_types_and_exact_fields_are_checked_before_grouping(bad):
    value=action();value['parameters']['mappings'][0]['targets']=[bad]
    with pytest.raises(ValueError, match='mapping_wire_shape'):
        m.normalize(value,m.GROUPED)


@pytest.mark.parametrize('bad', [None, {}, [{'item_id':'OP-A','targets':[]}],
    [{'item_id':'OP-A','targets':[target()],'extra':True}],
    [{'item_id':True,'targets':[target()]}], [row(numbers=range(9))]])
def test_raw_mapping_collection_and_row_shape_remain_hard_limits(bad):
    value=action();value['parameters']['mappings']=bad
    with pytest.raises(ValueError, match='mapping_wire_shape'):
        m.normalize(value,m.GROUPED)


def test_empty_draft_mapping_stays_empty_but_repair_requires_mapping():
    result, receipt=m.normalize(action([]),m.GROUPED)
    assert result['parameters']['mappings']==[] and receipt['positions']==[]
    with pytest.raises(ValueError,match='mapping_wire_shape'):
        m.normalize(action([],tool='repair_relations'),m.GROUPED)


def test_unknown_well_formed_references_are_left_for_complete_host_checks():
    original=action([row('UNKNOWN-ITEM',(100,)),row('UNKNOWN-ITEM',(101,))])
    result,_=m.normalize(original,m.GROUPED)
    assert result['parameters']['mappings']==[row('UNKNOWN-ITEM',(100,101))]


def test_separate_submissions_do_not_union_with_previous_mapping_targets():
    first,_=m.normalize(action([row(numbers=(0,)),row(numbers=(1,))]),m.GROUPED)
    second,_=m.normalize(action([row(numbers=(2,))]),m.GROUPED)
    assert first['parameters']['mappings']==[row(numbers=(0,1))]
    assert second['parameters']['mappings']==[row(numbers=(2,))]


def test_exact_inverse_paths_follow_interleaving_not_canonical_array_positions():
    _,receipt=m.normalize(action([row('OP-B',(1,2)),row('OP-A',(3,)),row('OP-B',(4,))]),m.GROUPED)
    assert m.raw_path(receipt,('parameters','mappings',0,'targets',2,'requirement_id')) == ('parameters','mappings',2,'targets',0,'requirement_id')
    assert m.raw_path(receipt,('parameters','mappings',1,'item_id')) == ('parameters','mappings',1,'item_id')
    assert m.raw_path(receipt,('parameters','requirements',0,'id')) == ('parameters','requirements',0,'id')
    assert m.raw_path(receipt,('reason',)) == ('reason',)
    for path in [('parameters','mappings'),('parameters','mappings',0),
                 ('parameters','mappings',0,'item_id'),('parameters','mappings',0,'targets')]:
        with pytest.raises(ValueError,match='mapping_inverse_ambiguous'):
            m.raw_path(receipt,path)


@pytest.mark.parametrize('suffix', [(3,), (False,), (0,'bogus'),(0,'targets',3),
    (0,'targets',-1),(0,'targets',False),(0,'targets',0,'extra'),(0,'targets',0,'index','extra')])
def test_inverse_path_refuses_missing_or_invalid_canonical_targets(suffix):
    _,receipt=m.normalize(action([row(),row(numbers=(1,))]),m.GROUPED)
    with pytest.raises(ValueError,match='mapping_canonical_path'):
        m.raw_path(receipt,('parameters','mappings')+suffix)


@pytest.mark.parametrize('where', ['raw', 'canonical', 'receipt_hash', 'receipt_positions'])
def test_persisted_receipt_requires_reconstruction_from_untouched_raw(where):
    original=action([row(),row(numbers=(1,))]);result,receipt=m.normalize(original,m.GROUPED)
    if where=='raw':original['reason']+='changed'
    elif where=='canonical':result['parameters']['mappings'][0]['targets'][0]['index']=1
    elif where=='receipt_hash':receipt['raw_action_sha256']='0'*64
    else:receipt['positions'][0]['canonical_target_indices']=[1]
    with pytest.raises(ValueError,match='mapping_receipt_mismatch'):
        m.verify_receipt(original,result,receipt,m.GROUPED)


def test_inverse_rejects_invalid_receipt_coordinates_before_using_them():
    _,receipt=m.normalize(action([row(),row(numbers=(1,))]),m.GROUPED)
    receipt['positions'][1]['canonical_target_indices']=[0]
    with pytest.raises(ValueError,match='mapping_receipt_positions'):
        m.raw_path(receipt,('parameters','mappings',0,'targets',0,'index'))
