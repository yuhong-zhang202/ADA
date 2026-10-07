"""Local-only native Ollama adapter. No cloud provider or fallback path."""
import json
from threading import Lock
from urllib.request import Request, build_opener, ProxyHandler

MODELS = ("qwen3.5:4b-q4_K_M", "qwen3:4b-instruct-2507-q4_K_M")
_REQUEST_LOCK = Lock()


class Ollama:
    def __init__(self, model, budget, temperature=0.0, seed=42):
        if model not in MODELS:
            raise ValueError("model not in approved local pair")
        self.model, self.budget = model, budget
        self.temperature, self.seed = temperature, seed
        self.opener = build_opener(ProxyHandler({}))

    def request(self, path, payload):
        body = json.dumps(payload).encode()
        req = Request("http://127.0.0.1:11434/api/" + path,
                      data=None if path in {"ps", "tags", "version"} else body,
                      headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=self.budget.operation_seconds) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("model_response_limit")
        return json.loads(raw)

    def propose(self, messages):
        if len(json.dumps(messages).encode()) + self.budget.output_tokens + 256 > 4096:
            raise ValueError("conservative_context_limit_no_truncation")
        payload = {"model": self.model, "messages": messages, "stream": False,
                   "format": "json", "keep_alive": "5m",
                   "options": {"num_ctx": 4096, "num_predict": self.budget.output_tokens,
                               "temperature": self.temperature, "seed": self.seed}}
        payload["options"].update({"top_k": 20, "top_p": 0.95, "repeat_penalty": 1.0, "presence_penalty": 0.0})
        if self.model.startswith("qwen3.5:"):
            payload["think"] = False
        with _REQUEST_LOCK:
            loaded = self.request("ps", {}).get("models", [])
            if any(m["name"] != self.model for m in loaded):
                raise ValueError("other_model_loaded")
            result = self.request("chat", payload)
        usage = {k: result.get(k) for k in ("prompt_eval_count", "eval_count", "total_duration", "load_duration", "prompt_eval_duration", "eval_duration", "done_reason")}
        if result.get("model") != self.model or result.get("done") is not True:
            raise ValueError("model_identity_or_completion_mismatch")
        if result.get("message", {}).get("thinking"):
            raise ValueError("unexpected_thinking_enabled")
        return result.get("message", {}).get("content", ""), usage

    def unload(self):
        return self.request("generate", {"model": self.model, "keep_alive": 0})
