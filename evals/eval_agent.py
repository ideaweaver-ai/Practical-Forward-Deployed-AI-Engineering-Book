"""Task Completion + Plan Quality + Plan Adherence + Tool Correctness for the triage agent.

Every metric grades the SAME run: the agent runs once per golden, then all four
judges score that run.

    Task Completion                 did the triage task get done? (DeepEval)
    Plan Quality (sees cluster)     G-Eval: ticket + plan + kubectl snapshot the planner saw
    Plan Adherence (custom)         G-Eval: ticket + plan + executor step results
    Tool Correctness                DeepEval: tools called vs golden expected_tools (soft match)

Task Completion is measured on an ``LLMTestCase`` after each agent run
(final answer vs the ticket / ideal answer). Plan Quality, Plan Adherence,
and Tool Correctness are scored on the same run.

Run (from the project root, with Kind lab up and OPENAI_API_KEY set):

    pip install -e .
    python -m evals.eval_agent                 # all goldens
    python -m evals.eval_agent --only 1 3      # goldens 1 and 3 (1-based)
    python -m evals.eval_agent --id triage_01_imagepull

Then open eval_results/reports/agent_eval_<date>_<time>.md.

Note: eval_results/ is gitignored and is not shipped in the repo. The runner
creates it locally when you run this module.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from deepeval.dataset import Golden
from deepeval.test_case import LLMTestCase, ToolCall

from evals.adherence_judge import adherence_test_case
from evals.metrics import (
    ADHERENCE_JUDGE,
    JUDGE_MODEL,
    PLAN_QUALITY_JUDGE,
    TOOL_CORRECTNESS,
    make_plan_adherence_judge,
    make_plan_quality_judge,
    make_task_completion,
    make_tool_correctness,
)
from evals.plan_judge import plan_test_case
from evals.report import print_summary, write_report
from evals.tool_calls import ToolCallRecorder, expected_tools_from_golden
from k8s_triage_agent.agent import (
    PLANNER_MODEL,
    RECURSION_LIMIT,
    WORKER_MODEL,
    build_agent,
    run_agent,
)
from k8s_triage_agent.cluster import DEFAULT_NAMESPACE, cluster_snapshot, current_context
from k8s_triage_agent.config.parameter_config import PARAMS_PATH

GOLDENS_PATH = ROOT / "goldens" / "triage_goldens.json"
TASK_COMPLETION = "Task Completion"


def _to_tool_call(item) -> ToolCall:
    if isinstance(item, ToolCall):
        return item
    if isinstance(item, str):
        return ToolCall(name=item)
    return ToolCall(name=item["name"], input_parameters=item.get("input_parameters") or None)


def load_goldens(only: list[int] | None = None, only_ids: list[str] | None = None) -> list[Golden]:
    """Load triage_goldens.json into DeepEval Golden objects."""
    raw = json.loads(GOLDENS_PATH.read_text())
    goldens: list[Golden] = []
    for g in raw:
        goldens.append(
            Golden(
                input=g["input"],
                expected_output=g.get("ideal_answer"),
                expected_tools=[_to_tool_call(t) for t in (g.get("expected_tools") or [])],
                additional_metadata={
                    "id": g.get("id"),
                    "difficulty": g.get("difficulty"),
                    "category": g.get("category"),
                    "success_criteria": g.get("success_criteria"),
                },
            )
        )

    if only_ids:
        want = set(only_ids)
        goldens = [g for g in goldens if (g.additional_metadata or {}).get("id") in want]
        missing = want - {(g.additional_metadata or {}).get("id") for g in goldens}
        if missing:
            raise SystemExit(f"Unknown golden id(s): {', '.join(sorted(missing))}")
    if only:
        goldens = [goldens[n - 1] for n in only]

    return goldens


def run_metadata(kubectl_context: str) -> dict:
    return {
        "Planner model": PLANNER_MODEL,
        "Worker model": WORKER_MODEL,
        "Judge model": JUDGE_MODEL,
        "Recursion limit": RECURSION_LIMIT,
        "Namespace": DEFAULT_NAMESPACE,
        "kubectl context": kubectl_context,
        "Params file": str(PARAMS_PATH.relative_to(ROOT)),
        "Goldens file": str(GOLDENS_PATH.relative_to(ROOT)),
        "Prompts": "hardcoded (agent.py)",
    }


def ensure_cluster() -> str:
    try:
        ctx = current_context()
        print(f"kubectl context: {ctx}")
        print(f"namespace: {DEFAULT_NAMESPACE}")
        return ctx
    except Exception as exc:
        print(f"ERROR: cannot reach cluster via kubectl: {exc}", file=sys.stderr)
        print("Run ./kind/scripts/setup.sh first.", file=sys.stderr)
        raise SystemExit(1) from exc


def _measure(metric, test_case) -> None:
    try:
        metric.measure(test_case)
    except Exception as e:
        metric.error = f"{type(e).__name__}: {e}"


def run_eval(
    only: list[int] | None = None,
    only_ids: list[str] | None = None,
) -> tuple[list, str | None]:
    """Run the agent and every metric on the goldens; write the report."""
    ctx = ensure_cluster()
    goldens = load_goldens(only=only, only_ids=only_ids)
    agent = build_agent()
    meta = run_metadata(ctx)

    rows = []
    report_path = None
    try:
        for golden in goldens:
            gid = (golden.additional_metadata or {}).get("id", "")
            print(f"\n→ {gid or golden.input[:60]}")

            snapshot = cluster_snapshot(DEFAULT_NAMESPACE)

            task_completion = make_task_completion()
            plan_judge = make_plan_quality_judge()
            adherence_judge = make_plan_adherence_judge()
            tool_correctness = make_tool_correctness()
            metrics = {
                TASK_COMPLETION: task_completion,
                PLAN_QUALITY_JUDGE: plan_judge,
                ADHERENCE_JUDGE: adherence_judge,
                TOOL_CORRECTNESS: tool_correctness,
            }

            recorder = ToolCallRecorder()
            state = run_agent(
                agent,
                golden.input,
                callbacks=[recorder],
                full=True,
            )
            rows.append((golden, metrics, state))

            answer = state.get("response") or ""
            meta_g = golden.additional_metadata or {}
            # Prefer the golden's success criteria as the task description when present
            task_hint = meta_g.get("success_criteria")

            completion_case = LLMTestCase(
                input=golden.input,
                actual_output=answer,
                expected_output=golden.expected_output,
                tools_called=recorder.tool_calls,
            )
            tools_test_case = LLMTestCase(
                input=golden.input,
                actual_output=answer,
                tools_called=recorder.tool_calls,
                expected_tools=expected_tools_from_golden(golden),
            )

            # Task Completion: if the metric accepts an explicit task, pass success_criteria
            if task_hint and hasattr(task_completion, "task"):
                task_completion.task = task_hint

            for judge, test_case in (
                (task_completion, completion_case),
                (plan_judge, plan_test_case(golden.input, state.get("plan") or [], snapshot)),
                (
                    adherence_judge,
                    adherence_test_case(
                        golden.input,
                        state.get("plan") or [],
                        state.get("past_steps") or [],
                    ),
                ),
                (tool_correctness, tools_test_case),
            ):
                _measure(judge, test_case)

            tool_names = ", ".join(t.name for t in recorder.tool_calls) or "(none)"
            print(f"  tools: {tool_names}")
            for name, metric in metrics.items():
                score = getattr(metric, "score", None)
                err = getattr(metric, "error", None)
                if err:
                    print(f"  {name}: ERROR ({err})")
                elif score is not None:
                    print(f"  {name}: {score:.2f}")
    finally:
        if rows:
            print_summary(rows)
            report_path = write_report(rows, "agent_eval", meta)
            print("\nReport:", report_path)
    return rows, report_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate the Kubernetes triage agent")
    parser.add_argument(
        "--only",
        type=int,
        nargs="+",
        help="run only these golden numbers (1-based, order in triage_goldens.json)",
    )
    parser.add_argument(
        "--id",
        dest="only_ids",
        nargs="+",
        help="run only these golden ids (e.g. triage_01_imagepull)",
    )
    args = parser.parse_args()
    run_eval(only=args.only, only_ids=args.only_ids)
