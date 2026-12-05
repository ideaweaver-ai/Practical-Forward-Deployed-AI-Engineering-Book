#!/usr/bin/env bash
# Start a self-hosted MLflow tracking server for the triage lab.
#
# Backend:  SQLite at mlflow-data/mlflow.db
# Artifacts: mlflow-data/artifacts/ (served through the tracking server)
# UI:        http://127.0.0.1:5000
#
# Usage (from repo root, venv active, eval extras installed):
#   ./scripts/start-mlflow-server.sh
#
# Keep this terminal open while you run:
#   python -m k8s_triage_agent.experimentation.execute_local_mlflow_pipeline

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

DATA_DIR="${MLFLOW_DATA_DIR:-${ROOT}/mlflow-data}"
HOST="${MLFLOW_HOST:-127.0.0.1}"
PORT="${MLFLOW_PORT:-5000}"
BACKEND_URI="${MLFLOW_BACKEND_STORE_URI:-sqlite:///${DATA_DIR}/mlflow.db}"
ARTIFACTS_DEST="${MLFLOW_ARTIFACTS_DESTINATION:-${DATA_DIR}/artifacts}"

if ! command -v mlflow >/dev/null 2>&1; then
  echo "error: mlflow not found. Install with: pip install -e \".[eval]\"" >&2
  exit 1
fi

mkdir -p "${DATA_DIR}/artifacts"

echo "Starting MLflow tracking server"
echo "  backend:   ${BACKEND_URI}"
echo "  artifacts: ${ARTIFACTS_DEST}"
echo "  UI:        http://${HOST}:${PORT}"
echo
echo "Leave this process running. In another terminal, run the local experiment pipeline."
echo

exec mlflow server \
  --backend-store-uri "${BACKEND_URI}" \
  --artifacts-destination "${ARTIFACTS_DEST}" \
  --serve-artifacts \
  --host "${HOST}" \
  --port "${PORT}"
