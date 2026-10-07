"""Transport simulation only; does not prove a real local model response."""
import json
import pytest
from ada.adapters.ollama import Ollama, MODELS
from ada.domain.contracts import Budget


def test_no_unapproved_or_cloud_model():
    with pytest.raises(ValueError): Ollama("qwen3:4b", Budget())
    with pytest.raises(ValueError): Ollama("cloud-provider", Budget())


@pytest.mark.parametrize("model", MODELS)
def test_exact_sampling_thinking_and_local_response(monkeypatch,model):
    adapter=Ollama(model,Budget())
    calls=[]
    def respond(path,payload):
        calls.append((path,payload))
        if path=="ps": return {"models":[]}
        return {"model":model,"done":True,"message":{"content":"{}"},"eval_count":2}
    monkeypatch.setattr(adapter,"request",respond)
    raw,usage=adapter.propose([{"role":"user","content":"small"}])
    payload=calls[-1][1]
    assert payload["model"]==model and payload["options"]["num_ctx"]==4096
    assert payload.get("think") is False if model.startswith("qwen3.5") else "think" not in payload
    assert raw=="{}" and usage["eval_count"]==2


def test_other_loaded_model_rejected(monkeypatch):
    adapter=Ollama(MODELS[0],Budget())
    monkeypatch.setattr(adapter,"request",lambda *a:{"models":[{"name":MODELS[1]}]})
    with pytest.raises(ValueError,match="other_model_loaded"): adapter.propose([])


def test_oversized_necessary_context_rejected_before_transport(monkeypatch):
    adapter=Ollama(MODELS[0],Budget())
    monkeypatch.setattr(adapter,"request",lambda *a:pytest.fail("must not send"))
    with pytest.raises(ValueError,match="context_limit"): adapter.propose([{"content":"x"*4096}])
