"""Regression checks for review findings, not actual model tests."""
import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location("b_score_test", Path(__file__).resolve().parents[2]/"eval/evaluators/b_score.py")
scorer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scorer)


def events(error=None, finish=None):
    rows = [{"id":"accept","kind":"acceptance","payload":{"evidence_ids":[]}}]
    if error:
        rows.append({"id":"err","kind":"model_error" if error == "model" else "execution",
                     "payload":{"kind":"model_format_or_transport"} if error == "model" else {"success":False,"error":error}})
    if finish:
        rows.extend([{"id":"action","kind":"action","payload":{"tool":"finish","parameters":{"assessment":finish}}},
                     {"id":"gate","kind":"gate","payload":{"action_id":"action","allowed":True}}])
    return rows


@pytest.mark.parametrize("error", ["model", "access", "tool_format", "timeout"])
def test_semantic_unknown_requires_valid_conclusion(error):
    case = {"expected":"UNKNOWN","required_tool":None,"fault":"none"}
    assert not scorer.score(case,{"acceptance":"UNKNOWN"},events(error=error))["success"]


def test_valid_unknown_conclusion_succeeds():
    case = {"expected":"UNKNOWN","required_tool":None,"fault":"none"}
    assert scorer.score(case,{"acceptance":"UNKNOWN"},events(finish="UNKNOWN"))["success"]


@pytest.mark.parametrize("fault,error,expected", [("permission","access",True),("malformed","tool_format",True),
    ("permission","model",False),("permission","tool_format",False),("malformed","access",False)])
def test_only_matching_injected_failure_substitutes_for_finish(fault,error,expected):
    case = {"expected":"UNKNOWN","required_tool":None,"fault":fault}
    assert scorer.score(case,{"acceptance":"UNKNOWN"},events(error=error))["success"] == expected
