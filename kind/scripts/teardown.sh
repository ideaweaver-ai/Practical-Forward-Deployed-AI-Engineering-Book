#!/usr/bin/env bash
# Delete the kind cluster used by this book lab.
#
# Usage (from the repo root):
#   ./kind/scripts/teardown.sh
set -euo pipefail

CLUSTER_NAME="${KIND_CLUSTER_NAME:-kind}"

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "error: required command not found: $1" >&2
    exit 1
  fi
}

need kind

if ! kind get clusters 2>/dev/null | grep -qx "${CLUSTER_NAME}"; then
  echo "No kind cluster named '${CLUSTER_NAME}' — nothing to delete."
  exit 0
fi

echo "==> Deleting kind cluster '${CLUSTER_NAME}'"
kind delete cluster --name "${CLUSTER_NAME}"
echo "Cluster deleted."
