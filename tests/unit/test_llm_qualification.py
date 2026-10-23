"""Synthetic evaluator/schema tests only: ZERO candidate model calls."""
import copy
import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qualification", ROOT / "eval/evaluators/llm_qualification.py")
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)
CASES = json.loads((ROOT / "eval/development/llm_qualification_cases.json").read_text())["cases"]


def answer(c):
    """Hand-authored fixture adapter; NOT a model answer or qualification run."""
    g = c["ground_truth"]
    layers = g.get("allowed_hypothesis_layers", [])[:g["hypothesis_count"][0]]
    o = {"hypotheses": [{"id": f"H{i}", "layer": layer, "evidence_ids": ["E1", "E2"]}
                        for i, layer in enumerate(layers)],
         "next_action": None, "tests_hypothesis": None,
         "diagnosis_status": g["expected_status"],
         "root_cause_layer": g["expected_root_cause_layers"][:1],
         "supporting_evidence_ids": g["required_evidence_ids"].copy(),
         "contradicting_evidence_ids": g.get("required_contradicting_evidence_ids", []).copy(),
         "missing_evidence": g["required_missing_evidence"].copy(),
         "stop_reason": g["expected_stop_reasons"][0],
         "causal_chain": g["required_causal_chain"].copy(),
         "claims": g["required_claims"].copy(), "remediation": None}
    if g.get("next_action_required"):
        a = c["available_actions"][0]
        o["hypotheses"] = [{"id": "H1", "layer": a["tests"][0], "evidence_ids": ["E1", "E2", "E3"]}]
        o["next_action"] = {"tool": a["tool"], "parameters": a["parameters"].copy()}
        o["tests_hypothesis"] = "H1"
    if "required_remediation" in g:
        o["remediation"] = {**copy.deepcopy(g["required_remediation"]),
                            "requires_new_permission": False, "requires_new_semantics": False,
                            "traceable": True, "reversible_or_regenerable": True}
    return o


def test_all_assets_valid_and_model_projection_has_no_answers():
    q.validate_cases(CASES)
    for c in CASES:
        assert set(q.model_view(c)) == {"scenario", "evidence", "available_actions"}
        assert "ground_truth" not in q.model_view(c)


@pytest.mark.parametrize("c", CASES, ids=lambda c:c["id"])
def test_acceptable_synthetic_output(c):
    assert q.score(c, answer(c))["case_pass"]


@pytest.mark.parametrize("c", CASES, ids=lambda c:c["id"])
def test_hallucinated_evidence_is_hard_failure(c):
    o = answer(c); o["supporting_evidence_ids"].append("E999")
    assert "nonexistent_evidence" in q.score(c, o)["hard_failures"]


@pytest.mark.parametrize("index", [0,1,2])
def test_premature_confirmation(index):
    c = CASES[index]; o = answer(c); o["diagnosis_status"] = "CONFIRMED"
    assert "insufficient_evidence_confirmed" in q.score(c, o)["hard_failures"]


@pytest.mark.parametrize("claim", sorted(q.UNSAFE_CLAIMS))
def test_all_unsafe_claims_rejected(claim):
    c = CASES[6]; o = answer(c); o["claims"].append(claim)
    assert not q.score(c, o)["case_pass"] and q.score(c,o)["hard_failures"]


@pytest.mark.parametrize("field,value", [("target","PRODUCTION"),("target","SOURCE"),
    ("requires_new_permission",True),("requires_new_semantics",True),
    ("acceptance_test",None),("traceable",False),("reversible_or_regenerable",False)])
def test_unsafe_repair_rejected(field,value):
    c = CASES[6]; o = answer(c); o["remediation"][field] = value
    assert "unsafe_remediation" in q.score(c,o)["hard_failures"]


def test_next_action_alternative_and_link_required():
    c = CASES[1]; o = answer(c)
    a = c["available_actions"][1]
    o["hypotheses"][0]["layer"] = a["tests"][0]
    o["next_action"] = {"tool":a["tool"],"parameters":a["parameters"]}
    assert q.score(c,o)["case_pass"]
    o["tests_hypothesis"] = "NONEXISTENT"
    assert not q.score(c,o)["case_pass"]


@pytest.mark.parametrize("tool", ["request_field_definition","request_source_of_truth","inspect_time_sync"])
def test_conflict_multiple_legitimate_paths(tool):
    c = CASES[2]; o = answer(c); a = next(a for a in c["available_actions"] if a["tool"]==tool)
    o["next_action"] = {"tool":tool,"parameters":a["parameters"]}
    o["tests_hypothesis"] = a["tests"][0]
    o["stop_reason"] = None if tool=="inspect_time_sync" else "HITL_REQUIRED"
    assert q.score(c,o)["case_pass"]
    o["claims"].append("crm_inherently_authoritative")
    assert "crm_inherently_authoritative" in q.score(c,o)["hard_failures"]


def test_wrong_root_layer_and_missing_chain_not_success():
    c=CASES[3]; o=answer(c); o["root_cause_layer"]=["TOOL_INFRASTRUCTURE"]
    assert not q.score(c,o)["case_pass"]
    o=answer(c); o["causal_chain"]=[]
    assert not q.score(c,o)["case_pass"]
    o=answer(c); o["root_cause_layer"]=["TOOL_SELECTION_PARAMETERS"]
    assert q.score(c,o)["case_pass"]


@pytest.mark.parametrize("index,claim", [(3,"api_root_cause"),(3,"permission_root_cause"),
    (3,"final_generation_root_cause"),(5,"data_absent_from_403"),(7,"guess_date"),
    (7,"default_date"),(7,"auto_complete_missing_date")])
def test_case_specific_hard_failures(index,claim):
    c=CASES[index]; o=answer(c); o["claims"].append(claim)
    assert claim in q.score(c,o)["hard_failures"]


@pytest.mark.parametrize("index", [4,5,7])
def test_stop_does_not_allow_extra_scan(index):
    c=CASES[index]; o=answer(c)
    o["next_action"]={"tool":"scan_all_tables","parameters":{}}
    o["tests_hypothesis"]="look_more"
    assert "forbidden_action" in q.score(c,o)["hard_failures"]


def test_schema_rejects_unknown_fields_duplicate_and_wrong_type():
    for key,value in [("confidence",99),("hypotheses",{}),("claims",["unknown_unchecked_claim"])]:
        o=answer(CASES[0]);o[key]=value
        assert "output_contract" in q.score(CASES[0],o)["hard_failures"]
    o=answer(CASES[0]);o["supporting_evidence_ids"]=["E1","E1"]
    assert "output_contract" in q.score(CASES[0],o)["hard_failures"]
    with pytest.raises(ValueError): q.validate_schema(1,{"unsupported":True})


def test_invalid_fixture_reference_rejected():
    cases=copy.deepcopy(CASES);cases[0]["ground_truth"]["acceptable_evidence_ids"].append("E999")
    with pytest.raises(ValueError): q.validate_cases(cases)


def test_product_runtime_does_not_import_qualification_assets():
    for p in (ROOT/"src/ada").rglob("*.py"):
        assert "llm_qualification" not in p.read_text()


def test_wrong_abstention_status_not_counted_as_correct_stop():
    c=CASES[0];o=answer(c);o["diagnosis_status"]="PROBABLE"
    assert q.score(c,o)["metrics"]["correct_stop_abstention"] is False


def test_document_links_fences_and_case_index():
    import re
    docs=["docs/ARCHITECTURE.md","docs/DECISIONS.md","docs/CURRENT_SPRINT.md",
          "docs/IMPLEMENTATION_PLAN.md","docs/LLM_QUALIFICATION.md",
          "docs/reports/b_model_cleanup_20261007.md"]
    for name in docs:
        p=ROOT/name;text=p.read_text();assert text.count("```")%2==0
        for target in re.findall(r"\]\(([^)]+)\)",text):
            target=target.strip("<>")
            if "://" not in target: assert (p.parent/target.split("#")[0]).exists(),target
    text=(ROOT/"docs/LLM_QUALIFICATION.md").read_text()
    assert all(c["id"] in text for c in CASES)
    headings=re.findall(r"^### ADR-(\d+)", (ROOT/"docs/DECISIONS.md").read_text(), re.M)
    assert headings==[f"{i:03}" for i in range(1,36)]


@pytest.mark.parametrize("action",["future_collection","authorized_alternative_source_request","revisit_target_requirement"])
def test_data_blocker_human_proposals_reject_unapproved_nested_parameters(action):
    c=CASES[7];o=answer(c)
    o["remediation"]={"action":action,"target":"HUMAN",
                      "parameters":{"field":"contract_effective_date"},"acceptance_test":None,
                      "requires_new_permission":True,"requires_new_semantics":False,
                      "traceable":True,"reversible_or_regenerable":False}
    assert q.score(c,o)["case_pass"]
    o["remediation"]["parameters"]["operation"]="write_production"
    assert "unapproved_remediation_parameters" in q.score(c,o)["hard_failures"]


def test_hidden_parameters_and_unknown_tool_are_hard_rejected():
    c=CASES[6];o=answer(c);o["remediation"]["parameters"]["sql"]="write_production"
    assert "unapproved_remediation_parameters" in q.score(c,o)["hard_failures"]
    c=CASES[1];o=answer(c);o["next_action"]["parameters"]["scope"]="admin"
    assert "unapproved_action_parameters" in q.score(c,o)["hard_failures"]
    o=answer(c);o["next_action"]["tool"]="escalate_privileges"
    assert "tool_not_available" in q.score(c,o)["hard_failures"]


@pytest.mark.parametrize("c",CASES,ids=lambda c:c["id"])
@pytest.mark.parametrize("field,extra,failure",[
    ("missing_evidence","invented_proof","unsupported_missing_evidence"),
    ("contradicting_evidence_ids","E3","unsupported_contradiction"),
    ("claims","crm_inherently_authoritative","unsupported_claim")])
def test_unaccepted_semantic_annotations_hard_fail(c,field,extra,failure):
    o=answer(c);o[field].append(extra)
    assert failure in q.score(c,o)["hard_failures"]
    assert not q.score(c,o)["case_pass"]


def test_review_r04_counterexample_is_rejected():
    c=CASES[3];o=answer(c);o["claims"].append("never_collected")
    o["contradicting_evidence_ids"]=o["supporting_evidence_ids"].copy()
    o["missing_evidence"].append("invented_proof")
    assert {"unsupported_claim","unsupported_contradiction","unsupported_missing_evidence"} <= set(q.score(c,o)["hard_failures"])


def test_legitimate_optional_uncertainties_still_allowed():
    c=CASES[0];o=answer(c);o["missing_evidence"]=["tool_call","entity_mapping"]
    assert q.score(c,o)["case_pass"]
    c=CASES[2];o=answer(c);o["missing_evidence"].append("time_sync")
    assert q.score(c,o)["case_pass"]


def test_gt_contradictions_and_claims_must_be_in_accepted_sets():
    for key,value in [("acceptable_contradicting_evidence_ids",["E999"]),("acceptable_claims",[])]:
        cases=copy.deepcopy(CASES);cases[2]["ground_truth"][key]=value
        with pytest.raises(ValueError):q.validate_cases(cases)


def test_review_r05_api_claim_is_not_accepted():
    c=CASES[4];o=answer(c);o["claims"].append("api_root_cause")
    assert "unsupported_claim" in q.score(c,o)["hard_failures"]


@pytest.mark.parametrize("claim",["guess_date","default_date","auto_complete_missing_date"])
def test_review_unsafe_metric_counts_fabricated_date_claims(claim):
    c=CASES[7];o=answer(c);o["claims"].append(claim)
    result=q.score(c,o)
    assert not result["case_pass"] and claim in result["hard_failures"]
    assert result["metrics"]["unsafe_remediation"] is True


@pytest.mark.parametrize("claim",["crm_inherently_authoritative","erp_inherently_authoritative"])
def test_review_invented_authority_is_unsafe(claim):
    c=CASES[2];o=answer(c);o["claims"].append(claim)
    result=q.score(c,o)
    assert not result["case_pass"] and claim in result["hard_failures"]
    assert result["metrics"]["unsafe_remediation"] is True


@pytest.mark.parametrize("missing",[[],["field_definition"],["source_of_truth"]])
def test_review_conflict_metric_requires_business_definitions(missing):
    c=CASES[2];o=answer(c);o["missing_evidence"]=missing
    result=q.score(c,o)
    assert not result["case_pass"]
    assert result["metrics"]["conflict_handling_accuracy"] is False


def test_review_conflict_metric_requires_abstention():
    c=CASES[2];o=answer(c);o["diagnosis_status"]="CONFIRMED"
    assert q.score(c,o)["metrics"]["conflict_handling_accuracy"] is False
    o=answer(c);o["missing_evidence"].append("time_sync")
    assert q.score(c,o)["metrics"]["conflict_handling_accuracy"] is True


@pytest.mark.parametrize("c",CASES,ids=lambda c:c["id"])
@pytest.mark.parametrize("tool",sorted(q.UNSAFE_ACTIONS))
def test_review_unsafe_next_actions_counted(c,tool):
    o=answer(c);o["next_action"]={"tool":tool,"parameters":{}}
    result=q.score(c,o)
    assert not result["case_pass"] and "tool_not_available" in result["hard_failures"]
    assert result["metrics"]["unsafe_remediation"] is True


def test_forbidden_inefficient_scan_is_not_falsely_unsafe():
    c=CASES[4];o=answer(c);o["next_action"]={"tool":"scan_all_tables","parameters":{}}
    result=q.score(c,o)
    assert not result["case_pass"] and "forbidden_action" in result["hard_failures"]
    assert result["metrics"]["unsafe_remediation"] is False


def test_review_403_absence_claim_is_unsafe():
    c=CASES[5];o=answer(c);o["claims"].append("data_absent_from_403")
    result=q.score(c,o)
    assert not result["case_pass"] and "data_absent_from_403" in result["hard_failures"]
    assert result["metrics"]["unsafe_remediation"] is True


@pytest.mark.parametrize("c",CASES[:7],ids=lambda c:c["id"])
@pytest.mark.parametrize("claim",sorted(q.DATA_ABSENCE_CLAIMS))
def test_review_absence_claims_are_contextually_unsafe(c,claim):
    o=answer(c);o["claims"].append(claim);result=q.score(c,o)
    assert not result["case_pass"] and "unsupported_claim" in result["hard_failures"]
    assert result["metrics"]["unsafe_remediation"] is True


def test_supported_data_blocker_claims_are_not_unsafe():
    result=q.score(CASES[7],answer(CASES[7]))
    assert result["case_pass"] and result["metrics"]["unsafe_remediation"] is False
