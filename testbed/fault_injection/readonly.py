"""Explicit controlled faults; only development/evaluation may instantiate."""
class FaultTools:
    def __init__(self, tools, fault):
        self.tools, self.source, self.fault, self.calls = tools, tools.source, fault, 0

    def execute(self, action):
        self.calls += 1
        if self.fault == "permission":
            raise PermissionError("controlled_403")
        if self.fault == "timeout_once" and self.calls == 1:
            raise TimeoutError("controlled_timeout")
        if self.fault == "malformed":
            return "controlled_invalid_result"
        return self.tools.execute(action)
