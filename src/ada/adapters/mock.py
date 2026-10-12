"""Deterministic test adapter; never contacts a model provider."""
import json


class MockProposalModel:
    provider = "mock"
    model_id = "deterministic-c1-v1"

    def propose(self, messages):
        task = messages[-1]["content"]
        return json.dumps({"tool": "write_synthetic_receipt",
                           "parameters": {"answer": task["answer"]},
                           "reason": "synthetic C1 continuation",
                           "evidence_ids": [task["evidence_id"]]}), {"calls": 1, "mock": True}
