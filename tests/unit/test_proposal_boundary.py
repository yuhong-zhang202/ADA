import json
import pytest
from ada.adapters.base import normalize_proposal
from ada.domain.contracts import Action


class RawModel:
    def propose(self, _):
        return json.dumps({"tool": "finish", "parameters": {"assessment": "UNKNOWN"},
                           "reason": "synthetic", "evidence_ids": []}), {"calls": 1}


class StructuredModel:
    def propose(self, _):
        return Action("finish", {"assessment": "UNKNOWN"}, "synthetic", []), {"calls": 1}


def test_adapter_normalizes_legacy_and_structured_proposals():
    for model in (RawModel(), StructuredModel()):
        result = normalize_proposal(model, [])
        assert result.action.tool == "finish" and result.usage == {"calls": 1}


def test_adapter_rejects_invalid_shape():
    class Invalid:
        def propose(self, _):
            return "{}", {"calls": 1}
    with pytest.raises(ValueError, match="invalid action shape"):
        normalize_proposal(Invalid(), [])
