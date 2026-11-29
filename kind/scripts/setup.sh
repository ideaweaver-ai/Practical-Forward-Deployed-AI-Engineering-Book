#!/usr/bin/env bash
# Create a local kind cluster and seed the intentional failure scenarios.
#
# Usage (from the repo root):
#   ./kind/scripts/setup.sh
#
# Idempotent: if the cluster already exists, skip create and re-apply manifests.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
KIND_DIR="${ROOT_DIR}/kind"
CLUSTER_NAME="${KIND_CLUSTER_NAME:-kind}"
CONFIG="${KIND_DIR}/cluster-config.yaml"
MANIFESTS="${KIND_DIR}/manifests"

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "error: required command not found: $1" >&2
    echo "See chapters/01-setting-up-kind.md for install steps." >&2
    exit 1
  fi
}

need docker
need kind
need kubectl

if ! docker info >/dev/null 2>&1; then
  echo "error: Docker is not running. Start Docker Desktop (or your Docker engine) and retry." >&2
  exit 1
fi

if kind get clusters 2>/dev/null | grep -qx "${CLUSTER_NAME}"; then
  echo "==> kind cluster '${CLUSTER_NAME}' already exists — skipping create"
else
  echo "==> Creating kind cluster '${CLUSTER_NAME}'"
  kind create cluster --name "${CLUSTER_NAME}" --config "${CONFIG}"
fi

echo "==> Waiting for nodes to be Ready"
kubectl wait --for=condition=Ready nodes --all --timeout=120s

echo "==> Applying broken lab workloads"
kubectl apply -f "${MANIFESTS}/crashloop-test.yaml"
kubectl apply -f "${MANIFESTS}/my-nginx.yaml"
kubectl apply -f "${MANIFESTS}/broken-service.yaml"

echo "==> Giving failing pods a few seconds to surface status"
sleep 8

echo
echo "==> Cluster context: $(kubectl config current-context)"
echo "==> Workload status:"
kubectl get pods,svc -n default -o wide
echo
echo "Done. Try:"
echo "  python main.py --snapshot"
echo "  python main.py \"Why is my-nginx not running?\""
