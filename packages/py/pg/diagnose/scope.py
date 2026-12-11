"""GateError: the refusal steps 9-12 raise when a gate does not pass (problems in plain words + a code).

Step 2 itself (scope) is pg.scope and services/orchestrator/scope_step.py. The file-based Diagnose scope step that lived
here, a copy of those rules, was retired on 2026-12-02 (owner: one pipeline).
"""


class GateError(Exception):
    def __init__(self, problems, code="GATE_FAILED"):
        super().__init__("; ".join(problems))
        self.problems, self.code = problems, code
