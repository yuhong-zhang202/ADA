"""Whole original wire capacity and inverse diagnostics, entirely offline."""
import copy

import pytest

from ada.adapters.catalog import digest
from ada.domain.mapping_representation import GROUPED
from scripts import mapping_representation_capacity_preflight as probe
from scripts.priority_interface_preflight import build
from tests.integration.test_priority_interface_preflight import action_for


@pytest.fixture
def repair_case(monkeypatch):
    monkeypatch.setattr(probe.audit.socket.socket,'connect',probe.audit.never_connect)
    monkeypatch.setattr(probe.audit.socket,'create_connection',probe.audit.never_connect)
    monkeypatch.setattr(probe.audit,'adapter',probe.adapter)
    monkeypatch.setattr(probe.audit,'REASONS',{'chinese_2048':probe.audit.REASONS['chinese_2048']})
    case=build('priority-interface-repair',audit_policy=probe.SEPARATED)
    case.host_state['manifest']['mapping_policy']=GROUPED
    return case


def test_original_not_shorter_canonical_candidate_is_in_correction_request(repair_case):
    action=vars(action_for('priority-interface-repair'))
    before=digest({'action':action,'envelope':repair_case.envelope,'state':repair_case.host_state})
    rows=probe.correction_rows(repair_case.envelope,None,'neutral-repair',160000,
        action,repair_case.host_state,target_count=8)
    assert len(rows)==1 and rows[0]['admitted']
    result=rows[0]
    assert result['raw_mapping_rows']==8 and result['canonical_mapping_rows']==1
    assert result['original_candidate_bytes']>result['canonical_candidate_bytes']
    assert result['input_measured_from_original_wire'] and result['whole_candidate_retained']
    assert result['whole_parent_payload_retained'] and result['ten_percent_margin']
    assert ['parameters','mappings',1,'targets',0,'index'] in result['diagnostic_paths']
    assert digest({'action':action,'envelope':repair_case.envelope,'state':repair_case.host_state})==before


def test_oversized_complete_correction_is_visible_failure(repair_case,monkeypatch):
    monkeypatch.setattr(probe.audit,'REASONS',{'chinese_65000':'中'*65000})
    rows=probe.correction_rows(repair_case.envelope,None,'oversized-repair',160000,
        vars(action_for('priority-interface-repair')),repair_case.host_state,target_count=8)
    assert len(rows)==1 and not rows[0]['admitted']
    assert rows[0]['whole_candidate_retained'] and rows[0]['reason_characters']==65000
    assert rows[0]['runtime_error'] in {'input_projection_too_large','input_token_reservation_insufficient'}


def test_wire_and_group_limits_remain_independent_stops():
    results=probe.boundary_report()
    assert len(results)==7 and all(r['passed'] for r in results)
    assert all(not r['semantic_acceptance'] for r in results)


def test_neutral_splitting_preserves_target_order_without_mutating_source(repair_case):
    action=vars(action_for('priority-interface-repair'));before=copy.deepcopy(action)
    split=probe.interleaved_action(action,repair_case.envelope,8)
    assert action==before and len(split['parameters']['mappings'])==8
    normalized,_=probe.normalize(split,GROUPED)
    targets=normalized['parameters']['mappings'][0]['targets']
    assert targets==[r['targets'][0] for r in split['parameters']['mappings']]
    assert len({tuple(sorted(t.items())) for t in targets})==8


def test_draft_type_correction_keeps_complete_unnormalizable_parent(repair_case):
    case=build('priority-interface-draft',audit_policy=probe.SEPARATED)
    case.host_state['manifest']['mapping_policy']=GROUPED
    rows=probe.correction_rows(case.envelope,None,'draft-type',100000,
        vars(action_for('priority-interface-draft')),case.host_state,target_count=8)
    assert len(rows)==1 and rows[0]['admitted']
    assert rows[0]['parent_normalization_error']=='thin_wire_shape'
    assert rows[0]['canonical_candidate_bytes'] is None
    assert rows[0]['corrected_full_host_valid'] and rows[0]['whole_candidate_retained']


def test_budget_legal_but_incomplete_capacity_failure_cannot_exit_as_admitted():
    result={'all_reachable_payloads_fit':True,'all_budget_legal_incomplete_payloads_fit':False,
        'all_boundaries_enforced':True,'all_measured_payloads_fit':False}
    assert not probe.admitted_report(result)
    result['all_budget_legal_incomplete_payloads_fit']=True
    assert probe.admitted_report(result)
