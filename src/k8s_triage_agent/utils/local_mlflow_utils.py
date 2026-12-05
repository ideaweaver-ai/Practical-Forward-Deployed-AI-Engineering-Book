"""MLflow helpers for a **self-hosted** tracking server (SQLite + local artifacts).

This module is the local-server counterpart to ``mlflow_utils.py`` (DagsHub).
It does not call DagsHub and does not change that path.

Champion / challenger tag scheme: one tag key ``stage``.

- champion — currently approved configuration
- challenger — new configuration under evaluation
- archived — previously approved configuration that was replaced

Configure with env vars (see ``.env.example``):

- ``MLFLOW_TRACKING_URI`` (default ``http://127.0.0.1:5000``)
- ``MLFLOW_EXPERIMENT_NAME`` (default ``k8s-triage-agent``)
"""

from __future__ import annotations

import os

import mlflow
from dotenv import load_dotenv
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from k8s_triage_agent.config.parameter_config import ROOT_DIR

load_dotenv(ROOT_DIR / ".env")

TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000").strip()
EXPERIMENT_NAME = os.getenv("MLFLOW_EXPERIMENT_NAME", "k8s-triage-agent").strip()

STAGE_TAG = "stage"
CHAMPION = "champion"
CHALLENGER = "challenger"
ARCHIVED = "archived"


def init_mlflow() -> str:
    """Point MLflow at the local tracking server and return the experiment id."""
    mlflow.set_tracking_uri(TRACKING_URI)
    return mlflow.set_experiment(EXPERIMENT_NAME).experiment_id


def find_runs_by_stage(stage_name: str, experiment_id: str) -> list:
    return mlflow.search_runs(
        experiment_ids=[experiment_id],
        filter_string=f"tags.{STAGE_TAG} = '{stage_name}'",
        output_format="list",
    )


def set_stage(run_id: str, stage_name: str) -> None:
    MlflowClient().set_tag(run_id, STAGE_TAG, stage_name)


def clear_stage(run_id: str) -> None:
    try:
        MlflowClient().delete_tag(run_id, STAGE_TAG)
    except MlflowException:
        pass


def demote_stale_challengers(experiment_id: str) -> int:
    """Clear leftover challenger tags (e.g. crashed runs). Returns how many."""
    stale = find_runs_by_stage(CHALLENGER, experiment_id)
    for run in stale:
        clear_stage(run.info.run_id)
    return len(stale)


if __name__ == "__main__":
    experiment_id = init_mlflow()
    print(f"experiment_id={experiment_id}")
    print(f"tracking_uri={TRACKING_URI}")
    for stage in (CHAMPION, CHALLENGER, ARCHIVED):
        for run in find_runs_by_stage(stage, experiment_id):
            print(f"{stage:<11} {run.info.run_name}  ({run.info.run_id})")
