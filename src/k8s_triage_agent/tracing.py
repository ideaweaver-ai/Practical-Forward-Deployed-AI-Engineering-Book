"""LangSmith tracing helpers for the triage agent.

LangSmith's current "Configure environment" flow (agent addressing) uses:

- ``LANGSMITH_TRACING=true``
- ``LANGSMITH_API_KEY``
- ``LANGSMITH_ENDPOINT`` (optional)
- ``LANGSMITH_AGENT_ID``          # agent record in LangSmith (not a display name)
- ``LANGSMITH_AGENT_ENVIRONMENT`` # local | development | staging | production

Do **not** also set ``LANGSMITH_PROJECT`` / ``LANGCHAIN_PROJECT`` /
``LANGCHAIN_SESSION`` — those are the legacy project destination and conflict
with agent addressing (SDK warns and may skip tracing).

Call ``configure_langsmith_tracing()`` once at process start. Use
``invoke_traced(...)`` so the root LangSmith row shows ``task`` → ``response``
(not graph-state fields like ``guardrail_status=ok``).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langsmith import traceable

_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env")

logger = logging.getLogger(__name__)

RUN_NAME = "k8s-triage-agent"
GRAPH_RUN_NAME = "k8s-triage-graph"
_LEGACY_DEST_VARS = (
    "LANGSMITH_PROJECT",
    "LANGCHAIN_PROJECT",
    "LANGCHAIN_SESSION",
)


def _truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def configure_langsmith_tracing() -> dict[str, Any]:
    """Normalize LangSmith env for agent addressing; return a status dict."""
    # Older LangChain clients still read LANGCHAIN_* aliases for key/endpoint/flag.
    if _truthy("LANGSMITH_TRACING") and not os.getenv("LANGCHAIN_TRACING_V2"):
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
    if os.getenv("LANGSMITH_API_KEY") and not os.getenv("LANGCHAIN_API_KEY"):
        os.environ["LANGCHAIN_API_KEY"] = os.environ["LANGSMITH_API_KEY"]
    if os.getenv("LANGSMITH_ENDPOINT") and not os.getenv("LANGCHAIN_ENDPOINT"):
        os.environ["LANGCHAIN_ENDPOINT"] = os.environ["LANGSMITH_ENDPOINT"]

    agent_id = os.getenv("LANGSMITH_AGENT_ID", "").strip()
    environment = os.getenv("LANGSMITH_AGENT_ENVIRONMENT", "").strip()
    enabled_flag = _truthy("LANGSMITH_TRACING") or _truthy("LANGCHAIN_TRACING_V2")
    has_key = bool(os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY"))
    endpoint = os.getenv("LANGSMITH_ENDPOINT") or "https://api.smith.langchain.com"

    # Agent addressing requires BOTH id and environment.
    agent_addressing = bool(agent_id and environment)
    partial_agent = bool(agent_id) ^ bool(environment)

    # Legacy project vars conflict with agent addressing — clear them when both
    # agent vars are present (matches LangSmith docs).
    cleared_legacy: list[str] = []
    if agent_addressing:
        for name in _LEGACY_DEST_VARS:
            if os.environ.pop(name, None) is not None:
                cleared_legacy.append(name)
        if cleared_legacy:
            logger.info(
                "Cleared legacy LangSmith destination vars (conflict with "
                "AGENT_ID/ENVIRONMENT): %s",
                ", ".join(cleared_legacy),
            )

    enabled = enabled_flag and has_key and agent_addressing and not partial_agent

    return {
        "enabled": enabled,
        "requested": enabled_flag,
        "has_api_key": has_key,
        "agent_id": agent_id or None,
        "environment": environment or None,
        "agent_addressing": agent_addressing,
        "partial_agent": partial_agent,
        "cleared_legacy": cleared_legacy,
        "endpoint": endpoint,
    }


def tracing_status_line(status: dict[str, Any] | None = None) -> str:
    """One-line summary for CLI / Streamlit sidebars."""
    status = status or configure_langsmith_tracing()
    if status["enabled"]:
        return (
            f"LangSmith tracing: on  agent={status['agent_id']}  "
            f"env={status['environment']}"
        )
    if status["requested"] and not status["has_api_key"]:
        return "LangSmith tracing: requested but LANGSMITH_API_KEY is missing"
    if status["partial_agent"]:
        return (
            "LangSmith tracing: set BOTH LANGSMITH_AGENT_ID and "
            "LANGSMITH_AGENT_ENVIRONMENT (LangSmith requires the pair)"
        )
    if status["requested"] and not status["agent_addressing"]:
        return (
            "LangSmith tracing: set LANGSMITH_AGENT_ID and "
            "LANGSMITH_AGENT_ENVIRONMENT to match your LangSmith agent"
        )
    return "LangSmith tracing: off"


def run_config(
    *,
    callbacks: list | None = None,
    recursion_limit: int,
    variant: str = "hardcoded",
) -> dict[str, Any]:
    """LangGraph invoke config (child span under the root ``invoke_traced`` run)."""
    status = configure_langsmith_tracing()
    config: dict[str, Any] = {
        "callbacks": callbacks or [],
        "recursion_limit": recursion_limit,
    }
    if not status["enabled"]:
        return config

    tags = ["k8s-triage", variant, status["environment"] or "local"]
    config.update(
        {
            # Child graph span — keep this name different from the root so the
            # Tracing table's top row is the @traceable parent with task/response.
            "run_name": GRAPH_RUN_NAME,
            "tags": tags,
            "metadata": {
                "agent": "k8s_triage_agent",
                "variant": variant,
                "langsmith_agent_id": status["agent_id"],
                "langsmith_agent_environment": status["environment"],
            },
        }
    )
    return config


def _process_trace_outputs(out: Any) -> dict[str, Any]:
    """Keep LangSmith Input/Output previews on task/response, not guardrail fields."""
    if isinstance(out, str):
        return {"response": out}
    if isinstance(out, dict):
        return {
            "response": out.get("response", ""),
            "plan": out.get("plan") or [],
            "guardrail_status": out.get("guardrail_status"),
            "guardrail_stage": out.get("guardrail_stage"),
        }
    return {"response": str(out)}


def initial_agent_state(task: str) -> dict[str, Any]:
    return {
        "task": task,
        "past_steps": [],
        "plan": [],
        "response": "",
        "guardrail_status": "ok",
        "guardrail_stage": "",
        "guardrail_message": "",
    }


def invoke_traced(
    agent,
    *,
    task: str,
    recursion_limit: int,
    variant: str = "hardcoded",
    callbacks: list | None = None,
    full: bool = False,
) -> Any:
    """Invoke the graph under a root LangSmith run whose Input is the task.

    Without this wrapper, LangSmith's table preview often shows graph-state
    strings like ``guardrail_status=ok`` / ``guardrail_stage=output`` instead
    of the user question and diagnosis.
    """
    configure_langsmith_tracing()
    config = run_config(
        callbacks=callbacks,
        recursion_limit=recursion_limit,
        variant=variant,
    )

    @traceable(
        name=RUN_NAME,
        process_inputs=lambda inp: {"task": inp.get("task", "")},
        process_outputs=_process_trace_outputs,
    )
    def _run(task: str):
        result = agent.invoke(initial_agent_state(task), config=config)
        return result if full else result.get("response", "")

    return _run(task)
