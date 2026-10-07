"""Single-agent LangGraph route with independent gate, tool and validation nodes."""
import json
import time
from dataclasses import replace
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from ada.domain.contracts import Action
from ada.context.build import build, PROMPT_VERSION
from ada.policies.gate import check
from ada.tools.validation.conditions import validate
from ada.agent.workflow import final_state
from ada.tools.investigation.read_only import valid_result


class GraphState(TypedDict):
    stop: bool
    observations: list
    evidence: list
    model_calls: int
    tool_calls: int
    action: object
    action_id: str
    gate_id: str
    reason: str
    result: dict


def run(requirement, model, tools, store, budget):
    source = tools.source
    began = time.monotonic()
    timeout_attempts = {}
    store.append(requirement, "use_case", {"task": requirement.description, "scope": "one explicit read-only requirement", "constraints": "local_only_no_writes"})
    store.append(requirement, "requirement", requirement.record())
    store.append(requirement, "configuration", {"budget": vars(budget), "prompt": PROMPT_VERSION, "source_version": source.version})
    store.append(requirement, "state", {"lifecycle": "INVESTIGATING", "outcome": None})

    def propose(s):
        if s["model_calls"] >= budget.model_calls or time.monotonic() - began >= budget.seconds:
            store.append(requirement, "budget_stop", {"reason": "run_or_requirement_budget", "model_calls": s["model_calls"], "tool_calls": s["tool_calls"]})
            return {"stop": True, "reason": "budget_exhausted"}
        s["model_calls"] += 1
        try:
            context = build(requirement, source.tables, s["observations"], [e["id"] for e in s["evidence"]], budget)
            # Every operation is bounded by remaining run/requirement time too.
            if hasattr(model, "budget"):
                model.budget = replace(budget, operation_seconds=min(budget.operation_seconds, max(0.01, budget.seconds - (time.monotonic() - began))))
            raw, usage = model.propose(context)
            # Bounded local response, no thinking field; never included in PR output.
            response_id = store.append(requirement, "model_usage", {"call": s["model_calls"], "usage": usage})
            store.artifact(response_id, {"content": raw})
            action = Action.parse(json.loads(raw))
            action_id = store.append(requirement, "action", vars(action))
            return {"action": action, "action_id": action_id, "model_calls": s["model_calls"]}
        except Exception as exc:
            # Never persist raw generated text, source values or exception details.
            kind = "model_timeout" if isinstance(exc, TimeoutError) else "model_format_or_transport"
            store.append(requirement, "model_error", {"kind": kind, "exception_type": type(exc).__name__, "call": s["model_calls"]})
            return {"stop": True, "reason": kind, "model_calls": s["model_calls"]}

    def gate(s):
        allowed, reason = check(s["action"], source, [e["id"] for e in s["evidence"]], s["tool_calls"], budget)
        gate_id = store.append(requirement, "gate", {"action_id": s["action_id"], "allowed": allowed, "reason": reason})
        return {"gate_id": gate_id, "stop": not allowed or s["action"].tool == "finish", "reason": reason}

    def execute(s):
        action = s["action"]
        count = s["tool_calls"] + 1
        try:
            observation = tools.execute(action)
            if not valid_result(action.tool, observation) or len(json.dumps(observation)) > 2000:
                raise ValueError("tool_result_contract")
            if time.monotonic() - began > budget.seconds:
                raise TimeoutError("run deadline")
            artifact = store.artifact(s["action_id"], observation)
            result_id = store.append(requirement, "execution", {"action_id": s["action_id"], "gate_id": s["gate_id"], "success": True, **artifact})
            evidence = {"source": source.path.name, "source_version": source.version, "tool": action.tool, "parameters": action.parameters, "observation": observation, "execution_id": result_id}
            evidence_id = store.append(requirement, "evidence", evidence)
            evidence["id"] = evidence_id
            return {"evidence": s["evidence"] + [evidence], "observations": s["observations"] + [{"tool": action.tool, "parameters": action.parameters, "result": observation}], "tool_calls": count}
        except Exception as exc:
            kind = "access" if isinstance(exc, PermissionError) else "timeout" if isinstance(exc, TimeoutError) else "tool_format"
            key = json.dumps({"tool": action.tool, "parameters": action.parameters}, sort_keys=True)
            if kind == "timeout":
                timeout_attempts[key] = timeout_attempts.get(key, 0) + 1
            store.append(requirement, "execution", {"action_id": s["action_id"], "gate_id": s["gate_id"], "success": False, "error": kind, "exception_type": type(exc).__name__})
            return {"observations": s["observations"] + [{"tool": action.tool, "error": kind}], "tool_calls": count,
                    "stop": kind != "timeout" or timeout_attempts.get(key, 0) >= 2, "reason": kind}

    def accept(s):
        store.append(requirement, "state", {"lifecycle": "VALIDATING", "outcome": None})
        if not source.unchanged():
            status, reason, refs = "UNKNOWN", "source_changed_requires_revalidation", []
        else:
            status, reason, refs = validate(requirement, s["evidence"], source.version)
        if s["reason"] in {"budget_exhausted", "tool_budget_exhausted"}:
            state = {"lifecycle": "TERMINAL", "outcome": "INCOMPLETE", "issues": [{"kind": "budget_exhausted"}]}
        else:
            state = final_state(status, reason)
        if status != "SATISFIED":
            store.append(requirement, "open_issue", {"unresolved": reason, "affected_requirements": [requirement.id],
                         "needed": "additional investigation or authorized clarification", "evidence_ids": refs})
        acceptance = {"requirement_id": requirement.id, "requirement_version": requirement.version,
                      "criterion": requirement.criterion, "source_version": source.version,
                      "status": status, "reason": reason, "evidence_ids": refs}
        acceptance_id = store.append(requirement, "acceptance", acceptance)
        store.append(requirement, "state", state)
        result = {"run_id": store.run_id, "requirement_id": requirement.id, "requirement_version": requirement.version,
                  "source_version": source.version, "acceptance_id": acceptance_id, "acceptance": status,
                  "state": state, "stop_reason": s["reason"], "model_calls": s["model_calls"],
                  "tool_calls": s["tool_calls"], "elapsed_seconds": time.monotonic() - began}
        store.append(requirement, "report", result)
        return {"result": result}

    graph = StateGraph(GraphState)
    for name, node in (("propose", propose), ("gate", gate), ("execute", execute), ("accept", accept)):
        graph.add_node(name, node)
    graph.add_edge(START, "propose")
    graph.add_conditional_edges("propose", lambda s: "accept" if s["stop"] else "gate")
    graph.add_conditional_edges("gate", lambda s: "accept" if s["stop"] else "execute")
    graph.add_conditional_edges("execute", lambda s: "accept" if s["stop"] else "propose")
    graph.add_edge("accept", END)
    final = graph.compile().invoke({"stop": False, "observations": [], "evidence": [], "model_calls": 0,
                                   "tool_calls": 0, "action": None, "action_id": "", "gate_id": "", "reason": "", "result": {}},
                                  {"recursion_limit": budget.model_calls * 4 + 5})
    return final["result"]
