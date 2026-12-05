"""Experiment pipeline: one eval run = one MLflow run on a **self-hosted** server.

Same logging shape as ``execute_experiment_pipeline.py`` (DagsHub), but talks to
``MLFLOW_TRACKING_URI`` via ``local_mlflow_utils`` — no DagsHub credentials.

Each run logs:

- params — everything in params.yaml (flattened), prompt versions, judge model
- metrics — average score per eval metric (same numbers as the report Aggregate)
- artifacts — golden_dataset/, reports/, prompts/, code/
- tag — stage=challenger

Only one challenger exists at a time: leftover challenger tags are cleared
before the new run starts.

Prerequisites:

1. Start the local tracking server (see ``scripts/start-mlflow-server.sh``)
2. Kind lab up
3. ``MLFLOW_TRACKING_URI`` in ``.env`` (default ``http://127.0.0.1:5000``)

Run (from the project root):

    python -m k8s_triage_agent.experimentation.execute_local_mlflow_pipeline
    python -m k8s_triage_agent.experimentation.execute_local_mlflow_pipeline --only 1 2
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import mlflow

from evals.eval_agent import GOLDENS_PATH, run_eval
from evals.metrics import JUDGE_MODEL
from evals.report import metric_averages
from k8s_triage_agent.config.parameter_config import params_config
from k8s_triage_agent.experimentation.execute_experiment_pipeline import (
    code_artifact_dir,
    flatten_params,
    get_run_traces,
    metric_key,
    prompt_versions_and_texts,
    return_code_files,
)
from k8s_triage_agent.utils.local_mlflow_utils import (
    CHALLENGER,
    TRACKING_URI,
    demote_stale_challengers,
    init_mlflow,
    set_stage,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run triage evals and log one MLflow run to a self-hosted tracking server."
        ),
    )
    parser.add_argument(
        "--only",
        type=int,
        nargs="+",
        help="run only these golden numbers (1-based)",
    )
    args = parser.parse_args(argv)

    experiment_id = init_mlflow()

    stale = demote_stale_challengers(experiment_id)
    if stale:
        print(f"Cleared the {CHALLENGER} tag from {stale} leftover run(s)")

    with mlflow.start_run() as run:
        set_stage(run.info.run_id, CHALLENGER)

        prompt_versions, prompt_texts = prompt_versions_and_texts()
        params_dict = flatten_params(params_config.model_dump())
        logged_params = {
            **{k: ("" if v is None else v) for k, v in params_dict.items()},
            **prompt_versions,
            "judge_model": JUDGE_MODEL,
        }
        mlflow.log_params(logged_params)

        start = time.time()
        rows, report_md = run_eval(args.only)
        if not rows or not report_md:
            raise SystemExit("Eval produced no rows/report; nothing to log.")

        metrics = {
            metric_key(name): round(avg, 2)
            for name, avg in metric_averages(rows).items()
        }
        mlflow.log_metrics(metrics)

        mlflow.log_artifact(str(GOLDENS_PATH), "golden_dataset")
        mlflow.log_artifact(report_md, "reports")
        mlflow.log_artifact(str(Path(report_md).with_suffix(".csv")), "reports")
        for trace_file in get_run_traces(since=start):
            mlflow.log_artifact(str(trace_file), "traces")
        for name, text in prompt_texts.items():
            mlflow.log_text(text, artifact_file=f"prompts/{name}.txt")
        for code_file in return_code_files():
            mlflow.log_artifact(str(code_file), code_artifact_dir(code_file))

    print(f"\nMLflow run: {run.info.run_name} ({run.info.run_id})")
    print(
        f"{TRACKING_URI}/#/experiments/{run.info.experiment_id}/runs/{run.info.run_id}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
