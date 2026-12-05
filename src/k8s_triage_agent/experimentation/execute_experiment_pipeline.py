"""Experiment pipeline: one eval run = one MLflow run on DagsHub.

Each run logs:

- params — everything in params.yaml (flattened), prompt versions, judge model
- metrics — average score per eval metric (same numbers as the report Aggregate)
- artifacts — golden_dataset/, reports/, prompts/, code/
- tag — stage=challenger

Only one challenger exists at a time: leftover challenger tags are cleared
before the new run starts.

Run (from the project root, Kind lab up, DAGSHUB_* set in .env):

    python -m k8s_triage_agent.experimentation.execute_experiment_pipeline
    python -m k8s_triage_agent.experimentation.execute_experiment_pipeline --only 1 2
"""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

import mlflow

from evals.eval_agent import GOLDENS_PATH, run_eval
from evals.metrics import JUDGE_MODEL, TRACES_DIR
from evals.report import metric_averages
from k8s_triage_agent.config.parameter_config import PARAMS_PATH, ROOT_DIR, params_config
from k8s_triage_agent.prompts import (
    EXECUTOR_PROMPT_NAME,
    EXECUTOR_SYSTEM_PROMPT,
    PLANNER_PROMPT_NAME,
    PLANNER_SYSTEM_PROMPT,
    PROMPT_DEFAULTS,
    RESPONDER_PROMPT_NAME,
    RESPONDER_SYSTEM_PROMPT,
    prompt_identifier,
)
from k8s_triage_agent.utils.mlflow_utils import (
    CHALLENGER,
    TRACKING_URI,
    demote_stale_challengers,
    init_mlflow,
    set_stage,
)

CODE_PACKAGE_GLOBS = (
    "*.py",
    "config/*.py",
    "utils/*.py",
    "experimentation/*.py",
)


def _mlflow_param_value(value):
    """MLflow params must be scalars; stringify lists / other values."""
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return ",".join(str(item) for item in value)
    return str(value)


def flatten_params(params_dict: dict, prefix: str = "") -> dict:
    """Flatten nested params with section prefixes.

    ``{"evals": {"judge_model": "x"}, "guards": {"judge_model": "y"}}``
    becomes ``evals_judge_model`` / ``guards_judge_model`` so leaf names
    that repeat across sections do not collide.
    """
    flat: dict = {}
    for key, value in params_dict.items():
        full_key = f"{prefix}_{key}" if prefix else key
        if isinstance(value, dict):
            for flat_key, flat_value in flatten_params(value, full_key).items():
                if flat_key in flat:
                    raise ValueError(f"Duplicate key found: {flat_key}")
                flat[flat_key] = flat_value
        else:
            if full_key in flat:
                raise ValueError(f"Duplicate key found: {full_key}")
            flat[full_key] = _mlflow_param_value(value)
    return flat


def metric_key(name: str) -> str:
    """MLflow rejects '(' and ')' in metric names."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def prompt_versions_and_texts() -> tuple[dict, dict]:
    """LangSmith version (or 'fallback') plus the system text for each role."""
    from k8s_triage_agent.prompts import load_system_prompt

    versions: dict[str, str] = {}
    texts: dict[str, str] = {}
    role_by_name = {
        PLANNER_PROMPT_NAME: ("planner", PLANNER_SYSTEM_PROMPT),
        EXECUTOR_PROMPT_NAME: ("executor", EXECUTOR_SYSTEM_PROMPT),
        RESPONDER_PROMPT_NAME: ("responder", RESPONDER_SYSTEM_PROMPT),
    }

    for name, (role, local_text) in role_by_name.items():
        default_text, _ = PROMPT_DEFAULTS.get(name, (local_text, ""))
        texts[name] = default_text
        versions[f"{role}_prompt_version"] = "fallback"
        try:
            from langsmith import Client

            client = Client()
            commits = list(client.list_prompt_commits(name, limit=1))
            if commits:
                commit = commits[0]
                versions[f"{role}_prompt_version"] = str(
                    getattr(commit, "commit_hash", None)
                    or getattr(commit, "id", None)
                    or "hub"
                )
            else:
                # Confirm the prompt exists via pull identifier
                client.pull_prompt(prompt_identifier(name))
                versions[f"{role}_prompt_version"] = "hub"
            texts[name] = load_system_prompt(name)
        except Exception:
            versions[f"{role}_prompt_version"] = "fallback"
            texts[name] = default_text

    return versions, texts


def return_code_files() -> list[Path]:
    """Agent package modules, eval suite, and params.yaml."""
    package_dir = ROOT_DIR / "src" / "k8s_triage_agent"
    code_files: list[Path] = []
    for pattern in CODE_PACKAGE_GLOBS:
        code_files.extend(sorted(package_dir.glob(pattern)))
    code_files.extend(sorted((ROOT_DIR / "evals").glob("*.py")))
    return code_files + [PARAMS_PATH]


def code_artifact_dir(code_file: Path) -> str:
    """Preserve project layout under code/ so same-named files do not collide."""
    return (Path("code") / code_file.parent.relative_to(ROOT_DIR)).as_posix()


def get_run_traces(since: float) -> list[Path]:
    if not TRACES_DIR.exists():
        return []
    return sorted(
        path for path in TRACES_DIR.glob("*.json") if path.stat().st_mtime >= since
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run triage evals and log one MLflow run to DagsHub.",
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
        # MLflow params must be strings / numbers; coerce None tag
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

    uri = TRACKING_URI or ""
    print(f"\nMLflow run: {run.info.run_name} ({run.info.run_id})")
    print(f"{uri}/#/experiments/{run.info.experiment_id}/runs/{run.info.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
