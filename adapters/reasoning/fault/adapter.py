"""Fault Reasoning adapter: replays fixtures/agentic/llm-faults.json in order
(malformed JSON, invented evidence ID, out-of-policy action, the same plan 5x).
Every output must be rejected by a named guardrail outside the model."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.ports import ReasoningOutput


class FaultReasoning:
    name = "fault"

    def __init__(self, faults_path: str | Path):
        data = json.loads(Path(faults_path).read_text(encoding="utf-8"))
        self.faults: list[dict[str, Any]] = list(data["faults"])
        self.position = 0

    def reason(self, task: str, payload: Mapping[str, Any]) -> ReasoningOutput:
        if self.position >= len(self.faults):
            return ReasoningOutput(adapter=self.name, model="fault-replay", raw_text="", available=False,
                                   error="fault script exhausted")
        fault = self.faults[self.position]
        self.position += 1
        return ReasoningOutput(adapter=self.name, model=f"fault-replay:{fault['id']}:{fault['kind']}",
                               raw_text=fault["raw_output"])
