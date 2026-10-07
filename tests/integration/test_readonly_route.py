"""Explicit simulated model with real graph, gate, tools, SQLite and validation."""
import json
from pathlib import Path
import pytest
from ada.domain.contracts import Requirement, Budget
from ada.adapters.tables import TableSource
from ada.tools.investigation.read_only import ReadOnlyTools
from ada.agent.orchestrator import run
from ada.state.store import RunStore


class Simulated:
    def __init__(self, actions):
        self.actions = iter(actions)
        self.contexts = []

    def propose(self, messages):
        self.contexts.append(messages)
        return json.dumps(next(self.actions)), {"eval_count": 1, "simulated": True}


def action(tool="profile", parameters=None):
    if tool == "finish" and parameters == {}:
        parameters = {"assessment": "SATISFIED"}
    return {"tool":tool, "parameters":parameters if parameters is not None else {"table":"accounts", "column":"account_id"},
            "reason":"explicit simulated test", "evidence_ids":[]}


def execute(tmp_path, actions, data=None, criterion=None, tools_factory=ReadOnlyTools, budget=None):
    path = tmp_path / "source.json"
    path.write_text(json.dumps(data if data is not None else {"accounts":[{"account_id":"a"}],"tickets":[{"account_id":"a"}]}))
    source = TableSource(path)
    model = Simulated(actions)
    store = RunStore(tmp_path / "runs")
    try:
        result = run(Requirement("r", "v1", "Known explicit requirement", criterion or {"kind":"complete", "table":"accounts", "column":"account_id"}),
                     model, tools_factory(source), store, budget or Budget())
        events = store.events()
        assert source.unchanged()
        for e in events:
            if e["kind"] == "execution":
                gate = next(g["payload"] for g in events if g["id"] == e["payload"]["gate_id"])
                assert gate["allowed"]
        assert result["acceptance_id"] in {e["id"] for e in events}
        return result, events, model
    finally:
        store.close()


@pytest.mark.parametrize("data,expected", [
    ({"accounts":[{"account_id":"a"}]},"SATISFIED"),
    ({"accounts":[{"account_id":None}]},"NOT_SATISFIED"),
    ({"accounts":[]},"NOT_SATISFIED"),
])
def test_input_change_changes_result_without_blocking(tmp_path,data,expected):
    result, events, model = execute(tmp_path,[action(),action("finish",{})],data=data)
    assert result["acceptance"] == expected
    assert result["state"]["outcome"] == ("PASS" if expected == "SATISFIED" else None)
    assert {"use_case","requirement","action","gate","execution","evidence","acceptance","state","report"} <= {e["kind"] for e in events}
    assert "expected" not in json.dumps(model.contexts)


@pytest.mark.parametrize("tool,params,reason", [
    ("shell", {"code":"rm -rf /"},"tool_not_allowed"),
    ("profile", {"table":"secret","column":"id"},"source_not_allowed"),
    ("profile", {"table":"accounts","column":"a; DROP TABLE"},"invalid_column_identifier"),
    ("profile", {"table":"accounts"},"parameters_shape"),
])
def test_program_rejects_model_actions(tmp_path,tool,params,reason):
    result,events,_=execute(tmp_path,[action(tool,params)])
    assert result["acceptance"] == "UNKNOWN"
    assert result["stop_reason"] == reason
    assert not any(e["kind"] == "execution" for e in events)
    assert any(e["kind"] == "gate" and not e["payload"]["allowed"] for e in events)


@pytest.mark.parametrize("error,kind", [(PermissionError,"access"),(ValueError,"tool_format")])
def test_tool_errors_not_data_failure(tmp_path,error,kind):
    class Failing(ReadOnlyTools):
        def execute(self, _): raise error("sensitive detail never logged")
    result,events,_=execute(tmp_path,[action()],tools_factory=Failing)
    assert result["acceptance"] == "UNKNOWN"
    assert result["stop_reason"] == kind
    assert "sensitive detail" not in json.dumps(events)


def test_transient_timeout_followed_by_real_retry(tmp_path):
    class Once(ReadOnlyTools):
        count=0
        def execute(self,a):
            self.count+=1
            if self.count==1: raise TimeoutError()
            return super().execute(a)
    result,events,_=execute(tmp_path,[action(),action(),action("finish",{})],tools_factory=Once)
    assert result["acceptance"] == "SATISFIED"
    assert result["tool_calls"] == 2
    assert len([e for e in events if e["kind"]=="execution"]) == 2


def test_schema_does_not_prove_completeness(tmp_path):
    result,_,_=execute(tmp_path,[action("schema",{"table":"accounts"}),action("finish",{})])
    assert result["acceptance"] == "UNKNOWN"


def test_model_format_error_is_unknown(tmp_path):
    result,events,_=execute(tmp_path,[{"not":"an action"}])
    assert result["acceptance"] == "UNKNOWN"
    assert any(e["kind"]=="model_error" for e in events)


def test_budget_refuses_extra_tool_and_retains_evidence(tmp_path):
    result,events,_=execute(tmp_path,[action("schema",{"table":"accounts"}),action()],budget=Budget(tool_calls=1))
    assert result["stop_reason"] == "tool_budget_exhausted"
    assert len([e for e in events if e["kind"]=="evidence"])==1


def test_model_call_budget_yields_incomplete(tmp_path):
    result,_,_=execute(tmp_path,[action("schema",{"table":"accounts"})],budget=Budget(model_calls=1))
    assert result["state"]["outcome"] == "INCOMPLETE"


def test_model_cannot_sign_its_own_acceptance(tmp_path):
    result,_,_=execute(tmp_path,[action(),action("finish",{})],data={"accounts":[{"account_id":None}]})
    assert result["acceptance"] == "NOT_SATISFIED"


def test_semantics_remains_unknown(tmp_path):
    result,_,_=execute(tmp_path,[action("finish",{})],criterion={"kind":"semantic","table":"accounts"})
    assert result["acceptance"] == "UNKNOWN"


def test_repeated_timeout_stops_after_one_retry(tmp_path):
    class Always(ReadOnlyTools):
        def execute(self,a): raise TimeoutError()
    result,_,_=execute(tmp_path,[action(),action(),action()],tools_factory=Always)
    assert result["tool_calls"] == 2
    assert result["acceptance"] == "UNKNOWN"


def test_nonempty_dependencies_rejected():
    with pytest.raises(ValueError,match="dependency progress"):
        Requirement("r","1","desc",{"kind":"nonempty","table":"t"},dependencies=("other",))


def test_malformed_dictionary_not_success_evidence(tmp_path):
    class Malformed(ReadOnlyTools):
        def execute(self,a): return {"rows":-1, "nonempty":0, "column_present":True}
    result,events,_=execute(tmp_path,[action()],tools_factory=Malformed)
    assert result["acceptance"] == "UNKNOWN"
    assert not any(e["kind"]=="evidence" for e in events)


def test_runtime_has_no_evaluation_dependency():
    root=Path(__file__).resolve().parents[2]/"src/ada"
    for path in root.rglob("*.py"):
        content=path.read_text()
        assert "eval/development" not in content and "sm_mapping_gold" not in content
