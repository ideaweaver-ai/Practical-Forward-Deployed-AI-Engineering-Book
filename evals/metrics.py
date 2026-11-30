"""Metrics used by the triage-agent eval.

A metric object stores its own score and reason, so eval_agent.py asks for a
fresh set for every golden.
"""

from __future__ import annotations

import os
from pathlib import Path

from deepeval.metrics import TaskCompletionMetric, ToolCorrectnessMetric

from evals.adherence_judge import make_adherence_judge
from evals.plan_judge import make_plan_judge
from k8s_triage_agent.config.parameter_config import params_config

ROOT = Path(__file__).resolve().parents[1]
JUDGE_MODEL = os.getenv("TRIAGE_JUDGE_MODEL") or params_config.evals.judge_model
THRESHOLD = float(
    os.getenv("TRIAGE_THRESHOLD") or params_config.evals.threshold
)

RESULTS_DIR = ROOT / "eval_results"
REPORTS_DIR = RESULTS_DIR / "reports"
TRACES_DIR = RESULTS_DIR / "traces"

PLAN_QUALITY_JUDGE = "Plan Quality (sees cluster)"
ADHERENCE_JUDGE = "Plan Adherence (custom)"
TOOL_CORRECTNESS = "Tool Correctness"


def make_task_completion():
    """Task Completion over the final answer (and optional expected_output)."""
    return TaskCompletionMetric(
        threshold=THRESHOLD,
        model=JUDGE_MODEL,
        include_reason=True,
        async_mode=False,
    )


def make_plan_quality_judge():
    return make_plan_judge(model=JUDGE_MODEL, threshold=THRESHOLD)


def make_plan_adherence_judge():
    return make_adherence_judge(model=JUDGE_MODEL, threshold=THRESHOLD)


def make_tool_correctness():
    """Tool Correctness vs golden expected_tools.

    Soft match by default: goldens list the *key* investigation tools, not
    every exploratory get_pods. Ordering is not required.
    """
    return ToolCorrectnessMetric(
        should_exact_match=False,
        should_consider_ordering=False,
        threshold=THRESHOLD,
        async_mode=False,
    )
