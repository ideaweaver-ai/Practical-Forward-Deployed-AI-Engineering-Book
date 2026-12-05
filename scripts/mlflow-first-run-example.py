#!/usr/bin/env python3
"""Tiny MLflow smoke test against a self-hosted tracking server.

Prerequisites: ./scripts/start-mlflow-server.sh is running.

    python scripts/mlflow-first-run-example.py

Then open http://127.0.0.1:5000 and look for experiment k8s-triage-agent /
run first-experiment. Scores here are illustrative — the real pipeline uses
DeepEval.
"""

from __future__ import annotations

import os
from pathlib import Path

import mlflow
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000").strip()
EXPERIMENT_NAME = os.getenv("MLFLOW_EXPERIMENT_NAME", "k8s-triage-agent").strip()


def main() -> int:
    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT_NAME)

    with mlflow.start_run(run_name="first-experiment"):
        mlflow.log_params(
            {
                "planner_model": "gpt-6-luna",
                "recursion_limit": 20,
            }
        )
        mlflow.log_metrics(
            {
                "plan_quality": 0.91,
                "tool_correctness": 0.89,
            }
        )
        mlflow.set_tag("stage", "challenger")

    print(f"Logged first-experiment to {TRACKING_URI} (experiment={EXPERIMENT_NAME})")
    print("Refresh http://127.0.0.1:5000 to inspect the run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
