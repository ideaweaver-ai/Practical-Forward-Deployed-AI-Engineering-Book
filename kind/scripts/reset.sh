#!/usr/bin/env bash
# Recreate the intentional failure scenarios without deleting the kind cluster.
#
# Use this before eval runs or demos so CrashLoop / ImagePull / bad Service
# start from a known state.
#
# Usage (from the repo root):
#   ./kind/scripts/reset.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MANIFESTS="${ROOT_DIR}/kind/manifests"

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "error: required command not found: $1" >&2
    exit 1
  fi
}

need kubectl

echo "==> Deleting previous lab workloads (ignore not-found)"
kubectl delete pod crashloop-test my-nginx web-backend --ignore-not-found --wait=false
kubectl delete svc broken-service --ignore-not-found --wait=false

# Wait briefly so names are free again (ImagePullBackOff pods can linger).
sleep 3

echo "==> Re-applying manifests"
kubectl apply -f "${MANIFESTS}/crashloop-test.yaml"
kubectl apply -f "${MANIFESTS}/my-nginx.yaml"
kubectl apply -f "${MANIFESTS}/broken-service.yaml"

echo "==> Waiting for statuses to settle"
sleep 8

kubectl get pods,svc -n default -o wide
echo
echo "Lab reset complete."
