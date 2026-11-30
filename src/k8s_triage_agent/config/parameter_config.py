"""Load and validate params.yaml at import time."""

from __future__ import annotations

from pathlib import Path

import yaml

from k8s_triage_agent.config.config_types import Params

ROOT_DIR = Path(__file__).resolve().parents[3]
PARAMS_PATH = ROOT_DIR / "params.yaml"


def load_config(params_path: Path | str) -> Params:
    """Load YAML and validate: missing/unknown keys or wrong types fail here."""
    with open(params_path, encoding="utf-8") as file:
        yaml_config = yaml.safe_load(file)

    return Params.model_validate(obj=yaml_config, strict=True)


params_config = load_config(PARAMS_PATH)
