import copy
import json
from pathlib import Path

import pytest

from ada.domain.readiness import DataRequirement
from ada.domain.requirement_review import merge_clause_review, validate_condition_reviews
from tests.integration.test_gate_a_route import requirements


def records():
    return [DataRequirement.parse(dict(requirements()[0],id='R-'+c,specification_refs=[c],dependencies=[]),{'X','Y'}).record() for c in ('X','Y')]


def note(rid='R-X',disposition='retained',refs=None):
    return {'requirement_id':rid,'challenge':'Could complete inputs describe an adverse result?',
            'disposition':disposition,'rationale':'The condition checks data availability, not business success.',
            'evidence_ids':['E1'] if refs is None else refs}


@pytest.mark.parametrize('attack',['duplicate','missing','wrong_id','disposition','unknown_evidence','uncited','duplicate_ref','nontext_ref','fake_retrieval'])
def test_condition_reviews_fail_closed_on_structural_attacks(attack):
    old=records();updates=old[:1];notes=[note()];cited=['E1'];evidence=[{'id':'E1','tool':'inspect_source'}]
    if attack=='duplicate':notes*=2
    elif attack=='missing':notes=[]
    elif attack=='wrong_id':notes[0]['requirement_id']='R-Y'
    elif attack=='disposition':notes[0]['disposition']='revised'
    elif attack=='unknown_evidence':notes[0]['evidence_ids']=['invented'];cited=['invented']
    elif attack=='uncited':cited=[]
    elif attack=='duplicate_ref':notes[0]['evidence_ids']=['E1','E1']
    elif attack=='nontext_ref':notes[0]['evidence_ids']=[{}]
    elif attack=='fake_retrieval':evidence=[{'id':'E1','tool':'retrieve_evidence'}]
    before=copy.deepcopy(old)
    with pytest.raises(ValueError,match='condition_review_'):
        validate_condition_reviews(notes,old,updates,evidence,cited,investigated=True)
    assert old==before


def test_clause_review_can_add_conditions_but_preserves_all_other_definitions():
    old=records();extra=DataRequirement.parse(dict(requirements()[0],id='Extra',specification_refs=['X'],dependencies=[]),{'X','Y'}).record()
    merged,done=merge_clause_review({'clauses':[{'id':'X'},{'id':'Y'}]},[],old,[old[0],extra])
    assert done==['X'] and merged[:2]==old and merged[2]==extra
    result=validate_condition_reviews([note(),note('Extra','added')],old,[old[0],extra],[{'id':'E1','tool':'draft_requirements'}],['E1'])
    assert result['candidate_self_review'] and not result['semantic_acceptance']
    assert result['reviewed_versions']=={'R-X':old[0]['version'],'Extra':extra['version']}


def test_run21_unchanged_refinement_cannot_masquerade_as_explained_revision():
    receipt=json.loads((Path(__file__).resolve().parents[2]/'docs/reports/gate_a_run21.json').read_text())
    action=next(a for a in receipt['actions'] if a['tool']=='refine_requirements')
    updates=[DataRequirement.parse(r,{f'S{i}' for i in range(1,9)}).record() for r in action['parameters']['requirements']]
    old=receipt['requirements'];snapshot=copy.deepcopy(old)
    assert all(r in old for r in updates)
    # Old receipt stays a real v17 failure; do not backfill explanations or accept it under the new mode.
    with pytest.raises(ValueError,match='condition_review_incomplete'):
        validate_condition_reviews([],old,updates,[],action['evidence_ids'],investigated=True)
    assert old==snapshot
