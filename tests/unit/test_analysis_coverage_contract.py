"""Specification-driven structure only; no semantic answers or business API calls."""
import copy
import json
from pathlib import Path

import pytest

from ada.adapters.readiness_schema import action_format,validate_native_schema
from ada.domain.readiness import validate_analysis


def analysis(clause):
    return dict(clause_id=clause,decisions_or_actions=['Observe event'],
                necessary_inputs=['Event timestamp'],draft_gaps=[],unsupported_assumptions=[])


@pytest.mark.parametrize('ids',[['ALERT','AUDIT','FOLLOWUP'],['X9','Z2']])
def test_native_count_and_references_cover_full_spec_not_deep_subset(ids):
    envelope={'role':'ada','specification':{'clauses':[{'id':i,'text':'Public capability'} for i in ids]},
              'state':{'phase':'requirement_analysis','validation_scope':{'deep_clause_ids':ids[:1]}}}
    before=copy.deepcopy(envelope)
    schema=action_format(envelope)['json_schema']['schema'];validate_native_schema(schema)
    field=schema['properties']['parameters']['properties']['analyses']
    assert field['minItems']==field['maxItems']==len(ids)
    assert field['items']['properties']['clause_id']['enum']==ids
    assert envelope==before
    # Full membership, not prescribed output ordering, is the host contract.
    validate_analysis([analysis(i) for i in reversed(ids)],ids)


@pytest.mark.parametrize('returned,missing,duplicates,unexpected',[
    (['A'],['B','C'],0,0), (['A','A','B'],['C'],1,0),
    (['A','B','OTHER'],['C'],0,1), (['A','B','C','C'],[],1,0)])
def test_host_feedback_identifies_structural_gap_without_business_answers(returned,missing,duplicates,unexpected):
    with pytest.raises(ValueError) as error:
        validate_analysis([analysis(i) for i in returned],['A','B','C'])
    message=str(error.value)
    assert f'missing={missing}' in message
    assert f'duplicate_count={duplicates}' in message and f'unexpected_count={unexpected}' in message
    assert 'Event timestamp' not in message


def test_actual_run23_partial_outputs_remain_rejected_with_specific_missing_clauses():
    receipt=json.loads((Path(__file__).parents[2]/'docs/reports/gate_a_run23.json').read_text())
    actions=receipt['actions'];assert len(actions)==2
    for action in actions:
        with pytest.raises(ValueError,match="missing=\\['S3', 'S4', 'S5', 'S6', 'S7', 'S8'\\]"):
            validate_analysis(action['parameters']['analyses'],[f'S{i}' for i in range(1,9)])
    assert receipt['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM' and not receipt['requirements']
