"""
Kubernetes triage agent — LangSmith prompt variant.

Same plan-and-execute graph as ``agent.py`` (including Guardrails AI Hub
nodes), but system prompts are loaded from LangSmith Prompt Hub (with a
local fallback). Use this file when you want externalized prompt management;
keep ``agent.py`` for the hardcoded baseline.

Graph:

    START ──► input_guard ──(ok)──► planner ──► action_guard ──(ok)──► executor ...
                    │                                  │                    │
                    └──(blocked)──► guard_fallback ◄───┘                    │
                                           ▲         └──(done)──► responder ──► output_guard
                                           └────────────────(blocked)─────────────┘

Push prompts once:

    python -m k8s_triage_agent.push_prompts

Run (from the project root, after ``pip install -e .``):

    python -c "from k8s_triage_agent.agents_langsmith import main; raise SystemExit(main())"
    # or:
    python -m k8s_triage_agent.agents_langsmith "Why is my-nginx not running?"

Streamlit UI (LangSmith prompts, optional cache refresh without process restart):

    streamlit run frontend/app_langsmith.py
"""

from __future__ import annotations

import argparse
import logging
import operator
import os
import sys
from pathlib import Path
from typing import Annotated, TypedDict

_ROOT = Path(__file__).resolve().parents[2]

from dotenv import load_dotenv
from guardrails.errors import ValidationError
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from .cluster import (
    DEFAULT_NAMESPACE,
    cluster_snapshot,
    current_context,
)
from .config.parameter_config import params_config
from .guards import (
    GENERIC_BLOCK_MESSAGE,
    validate_input,
    validate_output,
    validate_plan,
)
from .prompts import (
    EXECUTOR_PROMPT_NAME,
    PLANNER_PROMPT_NAME,
    RESPONDER_PROMPT_NAME,
    clear_prompt_cache,
    load_system_prompt,
)
from .tools import TOOL_LIST, TOOLS
from .tracing import configure_langsmith_tracing, invoke_traced, tracing_status_line

load_dotenv(_ROOT / ".env")

logger = logging.getLogger(__name__)
configure_langsmith_tracing()

PLANNER_MODEL = os.getenv("TRIAGE_PLANNER_MODEL") or params_config.agent.planner_model
WORKER_MODEL = os.getenv("TRIAGE_WORKER_MODEL") or params_config.agent.worker_model
RECURSION_LIMIT = params_config.agent.recursion_limit


def _as_text(content) -> str:
    """Normalize LLM message content to a plain string."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                parts.append(str(block.get("text") or block.get("content") or ""))
            else:
                text = getattr(block, "text", None)
                parts.append(text if isinstance(text, str) else str(block))
        return "\n".join(p for p in parts if p)
    return str(content)


class Plan(BaseModel):
    """The planner's structured output."""

    steps: list[str] = Field(description="Ordered investigation steps to diagnose the issue")


class PlanExecuteState(TypedDict):
    task: str
    plan: list[str]
    past_steps: Annotated[list[tuple[str, str]], operator.add]
    response: str
    guardrail_status: str
    guardrail_stage: str
    guardrail_message: str


def build_agent(llm=None, planner_llm=None, *, refresh_prompts: bool = False):
    """Build the plan-and-execute graph using LangSmith-managed system prompts.

    Set ``refresh_prompts=True`` to clear the in-process LangSmith pull cache
    before loading, so edits in Prompt Hub apply without restarting the process.
    """
    if refresh_prompts:
        clear_prompt_cache()

    # gpt-6-luna only allows the default temperature (1); do not pass temperature=0
    llm = llm or ChatOpenAI(model=WORKER_MODEL)
    planner_llm = planner_llm or ChatOpenAI(model=PLANNER_MODEL)
    structured_planner = planner_llm.with_structured_output(Plan)

    planner_system = load_system_prompt(
        PLANNER_PROMPT_NAME,
        default_namespace=DEFAULT_NAMESPACE,
        tool_list=TOOL_LIST,
    )
    executor_system = load_system_prompt(EXECUTOR_PROMPT_NAME)
    responder_system = load_system_prompt(RESPONDER_PROMPT_NAME)

    step_executor = create_agent(
        llm,
        tools=TOOLS,
        system_prompt=executor_system,
        name="k8s_step_executor",
    )

    def input_guard_node(state: PlanExecuteState) -> dict:
        try:
            validate_input(state["task"])
        except ValidationError as error:
            logger.info("Input guard blocked the run: %s", error)
            return {
                "guardrail_status": "exception",
                "guardrail_stage": "input",
                "guardrail_message": str(error),
            }
        return {
            "guardrail_status": "ok",
            "guardrail_stage": "input",
            "guardrail_message": "",
        }

    def action_guard_node(state: PlanExecuteState) -> dict:
        try:
            if state.get("plan"):
                validate_plan(state["plan"])
        except ValidationError as error:
            logger.info("Action guard blocked the plan: %s", error)
            return {
                "guardrail_status": "exception",
                "guardrail_stage": "action",
                "guardrail_message": str(error),
            }
        return {
            "guardrail_status": "ok",
            "guardrail_stage": "action",
            "guardrail_message": "",
        }

    def output_guard_node(state: PlanExecuteState) -> dict:
        try:
            validate_output(state.get("response") or "")
        except ValidationError as error:
            logger.info("Output guard blocked the answer: %s", error)
            return {
                "guardrail_status": "exception",
                "guardrail_stage": "output",
                "guardrail_message": str(error),
            }
        return {
            "guardrail_status": "ok",
            "guardrail_stage": "output",
            "guardrail_message": "",
        }

    def guard_fallback(state: PlanExecuteState) -> dict:
        return {"plan": [], "response": GENERIC_BLOCK_MESSAGE}

    def guardrail_router(state: PlanExecuteState) -> str:
        return state.get("guardrail_status") or "ok"

    def planner(state: PlanExecuteState):
        snapshot = cluster_snapshot(DEFAULT_NAMESPACE)
        plan = structured_planner.invoke(
            [
                SystemMessage(planner_system),
                HumanMessage(
                    f"TASK: {state['task']}\n\nCURRENT CLUSTER SNAPSHOT:\n{snapshot}"
                ),
            ]
        )
        return {"plan": plan.steps}

    def executor(state: PlanExecuteState):
        plan, done = state["plan"], state["past_steps"]
        i = len(done)
        step = plan[i]
        done_text = (
            "\n".join(f"{n}. {s} -> {r}" for n, (s, r) in enumerate(done, 1))
            or "(none yet)"
        )
        prompt = (
            f"COMPLETED STEPS:\n{done_text}\n\n"
            f"CURRENT STEP ({i + 1}): {step}"
        )
        result = step_executor.invoke({"messages": [HumanMessage(prompt)]})
        return {"past_steps": [(step, _as_text(result["messages"][-1].content))]}

    def more_steps(state: PlanExecuteState) -> str:
        return "executor" if len(state["past_steps"]) < len(state["plan"]) else "responder"

    def responder(state: PlanExecuteState):
        results = "\n".join(f"- {s}: {r}" for s, r in state["past_steps"])
        msg = llm.invoke(
            [
                SystemMessage(responder_system),
                HumanMessage(f"TASK: {state['task']}\n\nSTEP RESULTS:\n{results}"),
            ]
        )
        return {"response": _as_text(msg.content)}

    graph = StateGraph(PlanExecuteState)
    graph.add_node("input_guard", input_guard_node)
    graph.add_node("planner", planner)
    graph.add_node("action_guard", action_guard_node)
    graph.add_node("executor", executor)
    graph.add_node("responder", responder)
    graph.add_node("output_guard", output_guard_node)
    graph.add_node("guard_fallback", guard_fallback)

    graph.add_edge(START, "input_guard")
    graph.add_conditional_edges(
        "input_guard",
        guardrail_router,
        {"ok": "planner", "exception": "guard_fallback"},
    )
    graph.add_edge("planner", "action_guard")
    graph.add_conditional_edges(
        "action_guard",
        guardrail_router,
        {"ok": "executor", "exception": "guard_fallback"},
    )
    graph.add_conditional_edges(
        "executor",
        more_steps,
        {"executor": "executor", "responder": "responder"},
    )
    graph.add_edge("responder", "output_guard")
    graph.add_conditional_edges(
        "output_guard",
        guardrail_router,
        {"ok": END, "exception": "guard_fallback"},
    )
    graph.add_edge("guard_fallback", END)
    return graph.compile(name="k8s_triage_agent_langsmith")


def run_agent(agent, task: str, callbacks=None, full: bool = False):
    """Run one triage question. Returns the answer string, or full state if full=True."""
    return invoke_traced(
        agent,
        task=task,
        callbacks=callbacks,
        recursion_limit=RECURSION_LIMIT,
        variant="langsmith-prompts",
        full=full,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for the LangSmith-prompt variant."""
    parser = argparse.ArgumentParser(
        description="Kubernetes triage agent (LangSmith prompts).",
    )
    parser.add_argument(
        "question",
        nargs="*",
        help='Triage question, e.g. "Why is my-nginx not running?"',
    )
    parser.add_argument(
        "--snapshot",
        action="store_true",
        help="Print the cluster snapshot the planner would see, then exit.",
    )
    args = parser.parse_args(argv)

    try:
        ctx = current_context()
    except Exception as exc:
        print(f"Cannot reach kubectl / cluster: {exc}", file=sys.stderr)
        return 1

    print(f"context: {ctx}")
    print(f"namespace: {DEFAULT_NAMESPACE}")
    print("prompts: LangSmith (with local fallback)")
    print(tracing_status_line())

    if args.snapshot:
        print()
        print(cluster_snapshot(DEFAULT_NAMESPACE))
        return 0

    question = " ".join(args.question).strip()
    if not question:
        parser.print_help()
        print(
            '\nExample:\n  python -m k8s_triage_agent.agents_langsmith '
            '"Why is my-nginx not running?"',
            file=sys.stderr,
        )
        return 2

    print(f"\nTASK: {question}\n")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s:%(name)s: %(message)s")
    logging.getLogger("opentelemetry").setLevel(logging.CRITICAL)

    state = run_agent(build_agent(), question, full=True)

    if state.get("guardrail_status") == "exception":
        stage = state.get("guardrail_stage") or "guard"
        print(f"BLOCKED by {stage} guard.")
        print(f"\nRESPONSE:\n{_as_text(state.get('response', ''))}")
        return 0

    print("PLAN:")
    for n, step in enumerate(state.get("plan") or [], 1):
        print(f"  {n}. {step}")

    print("\nSTEPS:")
    for n, (step, result) in enumerate(state.get("past_steps") or [], 1):
        preview = _as_text(result).replace("\n", " ")
        if len(preview) > 240:
            preview = preview[:240] + "…"
        print(f"  {n}. {step}")
        print(f"     → {preview}")

    print(f"\nRESPONSE:\n{_as_text(state.get('response', ''))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
