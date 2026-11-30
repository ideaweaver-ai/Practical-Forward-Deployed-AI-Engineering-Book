"""MLflow helpers for logging triage experiments to DagsHub.

Champion / challenger tag scheme: one tag key ``stage``.

- champion — best run so far
- challenger — new run under test
- archived — former champion

Configure the DagsHub target with env vars (see ``.env.example``):

- ``DAGSHUB_REPO_OWNER``
- ``DAGSHUB_REPO_NAME``
- ``DAGSHUB_USER_TOKEN`` (or browser login on first local run)
"""

from __future__ import annotations

import os

import dagshub
import mlflow
from dotenv import load_dotenv
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from k8s_triage_agent.config.parameter_config import ROOT_DIR

load_dotenv(ROOT_DIR / ".env")

REPO_OWNER = os.getenv("DAGSHUB_REPO_OWNER", "").strip()
REPO_NAME = os.getenv("DAGSHUB_REPO_NAME", "").strip()
EXPERIMENT_NAME = os.getenv("DAGSHUB_EXPERIMENT_NAME", "k8s-triage-agent").strip()

STAGE_TAG = "stage"
CHAMPION = "champion"
CHALLENGER = "challenger"
ARCHIVED = "archived"


def tracking_uri() -> str:
    if not REPO_OWNER or not REPO_NAME:
        raise RuntimeError(
            "Set DAGSHUB_REPO_OWNER and DAGSHUB_REPO_NAME in .env "
            "(DagsHub owner/repo that owns the MLflow tracking server)."
        )
    return f"https://dagshub.com/{REPO_OWNER}/{REPO_NAME}.mlflow"


TRACKING_URI = None  # resolved lazily in init_mlflow so import stays light


def init_mlflow() -> str:
    """Point MLflow at DagsHub and return the experiment id."""
    global TRACKING_URI
    uri = tracking_uri()
    TRACKING_URI = uri
    dagshub.init(repo_owner=REPO_OWNER, repo_name=REPO_NAME, mlflow=True)
    mlflow.set_tracking_uri(uri)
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
