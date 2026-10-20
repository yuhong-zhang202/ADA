"""Explicit-input local read-only entry point; no evaluation imports."""
import argparse
import sys
import json
from pathlib import Path
from ada.domain.contracts import Requirement, Budget
from ada.adapters.tables import TableSource
from ada.adapters.ollama import Ollama, MODELS
from ada.tools.investigation.read_only import ReadOnlyTools
from ada.state.store import RunStore
from ada.agent.orchestrator import run


def main():
    if len(sys.argv)>1 and sys.argv[1]=="gate-a":
        from ada.cli_gate_a import main as gate_a
        return gate_a(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requirement", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--runs", type=Path, default=Path(".local/runs"))
    args = parser.parse_args()
    requirement = Requirement(**json.loads(args.requirement.read_text()))
    budget = Budget()
    store = RunStore(args.runs)
    try:
        result = run(requirement, Ollama(args.model, budget), ReadOnlyTools(TableSource(args.source)), store, budget)
        print(json.dumps(result, indent=2))
        print(f"Condition: {result['acceptance']}; stage: {result['state']['lifecycle']}. Not full ADA readiness.")
    finally:
        store.close()


if __name__ == "__main__":
    main()
