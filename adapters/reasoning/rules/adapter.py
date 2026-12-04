"""Deterministic rules Reasoning adapter (fallback when the LLM is off or down).

Phase 0 stub: it answers every task with an explicit "not decided" so the caller
routes the record to manual review. Phase 1 adds the rules for log -> failure mode,
diff + commit -> intent, and the operator narrative."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from core.ports import ReasoningOutput


class RulesReasoning:
    name = "rules"

    def reason(self, task: str, payload: Mapping[str, Any]) -> ReasoningOutput:
        body = {"task": task, "decision": "undecided",
                "unresolved": ["rules for this task are not implemented yet (Phase 1)"], "evidence_ids": []}
        return ReasoningOutput(adapter=self.name, model="deterministic-rules", raw_text=json.dumps(body))
