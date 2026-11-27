from copy import deepcopy

import pytest

from ada.adapters import incremental_drafts as draft


def state():
    return {'current_clause': {'id':'S2'}, 'current_clause_requirement_limit': 3,
            'validation_scope': {'deep_clause_ids':['S1','S2']},
            'requirements':[{'id':'req2','description':'Old','dependencies':[],
                             'version':1,'coverage':'deep','specification_refs':['S1']}],
            'relation_plan': {'operations':[{'id':'op1','clause_refs':['S2']}]},
            'source_obligation_plan': {'rows':[{'source_id':'S2','operation_ids':[]},
                                               {'source_id':'rule-A','operation_ids':['op1']},
                                               {'source_id':'other','operation_ids':[]}]}}


def test_incremental_rows_keep_frozen_prior_and_new_dependencies_and_mapping():
    initial = state()
    frozen = deepcopy(initial)
    wire = {draft.NEW_ROWS:[{'description':'First','dependencies':['req2']},
                            {'description':'Second','dependencies':['req1']}],
            'mappings':[{'item_id':'op1','targets':[{'requirement_id':'req2'}]}]}
    output = deepcopy(wire)
    draft.decode(output, initial)
    assert [r['id'] for r in output['requirements']] == ['req1','req3']
    assert [r['dependencies'] for r in output['requirements']] == [['req2'],['req1']]
    assert all(r['specification_refs']==['S2'] and r['coverage']=='deep' for r in output['requirements'])
    assert output['mappings'] == wire['mappings'] and initial == frozen
    draft.encode(output, initial)
    assert output == wire
    assert draft.guidance({'state':initial})['planned_source_rows_for_this_clause'] == ['S2','rule-A']


@pytest.mark.parametrize('key,value', [('id','req2'),('coverage','deep'),('specification_refs',['S1'])])
def test_client_cannot_supply_identity_or_scope(key, value):
    with pytest.raises(ValueError, match='identity_host_owned'):
        draft.decode({draft.NEW_ROWS:[{key:value,'description':'new'}]}, state())


def test_repeated_business_content_and_oversized_batch_are_rejected():
    with pytest.raises(ValueError, match='repeated_content'):
        draft.decode({draft.NEW_ROWS:[{'description':'Old','dependencies':[]}]}, state())
    with pytest.raises(ValueError, match='row_count'):
        draft.decode({draft.NEW_ROWS:[{}]*4}, state())


def test_scope_from_host_matches_legacy_and_non_deep_clauses():
    selected = state()
    selected['validation_scope'] = None
    assert draft.scope(selected) == (['S2'], 'deep')
    selected['validation_scope'] = {'deep_clause_ids':['S1']}
    assert draft.scope(selected) == (['S2'], 'not_evaluated')
