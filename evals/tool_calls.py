"""Record tool calls for Tool Correctness against triage_goldens.json.

For Kubernetes triage we mostly care about *which* tools were called
(describe_pod, get_events, …). Golden ``expected_tools`` often list only the
key investigation tools, not every exploratory ``get_pods``, so eval_agent
uses soft (non-exact) ToolCorrectness.
"""

from __future__ import annotations

from deepeval.test_case import ToolCall
from langchain_core.callbacks import BaseCallbackHandler


def to_tool_call(item) -> ToolCall:
    """Normalize a golden expected_tools entry or a live call into ToolCall."""
    if isinstance(item, ToolCall):
        return item
    if isinstance(item, str):
        return ToolCall(name=item)
    name = item.get("name")
    params = item.get("input_parameters")
    return ToolCall(name=name, input_parameters=params or None)


def expected_tools_from_golden(golden) -> list[ToolCall]:
    raw = getattr(golden, "expected_tools", None)
    if raw is None and isinstance(golden, dict):
        raw = golden.get("expected_tools")
    return [to_tool_call(t) for t in (raw or [])]


class ToolCallRecorder(BaseCallbackHandler):
    """LangChain callback: collects every tool call of one run, in order."""

    def __init__(self):
        self.tool_calls: list[ToolCall] = []

    def on_tool_start(self, serialized, input_str, *, inputs=None, **kwargs):
        name = (serialized or {}).get("name") or "unknown"
        if isinstance(inputs, dict):
            params = {k: str(v) for k, v in inputs.items()}
        elif input_str:
            params = {"input": str(input_str)}
        else:
            params = None
        self.tool_calls.append(ToolCall(name=name, input_parameters=params))
