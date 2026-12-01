#!/usr/bin/env bash
# Apply the intentional Kind lab failures to the *current* kubectl context.
# Use this on EKS (or any cluster) so the Streamlit triage agent has the same
# broken workloads to diagnose — without running Kind on your laptop.
#
# Prerequisites:
#   - kubectl pointed at the target cluster (e.g. after create-eks-cluster.sh)
#   - permission to create pods/services in the target namespace (default)
#
# Usage:
#   ./scripts/apply-broken-lab.sh
#   LAB_NAMESPACE=default ./scripts/apply-broken-lab.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NAMESPACE="${LAB_NAMESPACE:-default}"
MANIFEST_DIR="${ROOT}/kind/manifests"

if ! command -v kubectl >/dev/null 2>&1; then
  echo "error: kubectl not found" >&2
  exit 1
fi

CTX="$(kubectl config current-context 2>/dev/null || true)"
if [[ -z "${CTX}" ]]; then
  echo "error: no kubectl current-context; run aws eks update-kubeconfig first" >&2
  exit 1
fi

echo "Context:   ${CTX}"
echo "Namespace: ${NAMESPACE}"
echo "Applying broken lab manifests from ${MANIFEST_DIR} ..."
echo

kubectl get ns "${NAMESPACE}" >/dev/null 2>&1 \
  || kubectl create namespace "${NAMESPACE}"

# Rewrite namespace in manifests if needed (files hardcode default).
apply_one() {
  local file="$1"
  if [[ "${NAMESPACE}" == "default" ]]; then
    kubectl apply -f "${file}"
  else
    sed "s/namespace: default/namespace: ${NAMESPACE}/g" "${file}" \
      | kubectl apply -f -
  fi
}

apply_one "${MANIFEST_DIR}/my-nginx.yaml"
apply_one "${MANIFEST_DIR}/crashloop-test.yaml"
apply_one "${MANIFEST_DIR}/broken-service.yaml"

echo
echo "Workloads (expect ImagePullBackOff / CrashLoopBackOff / empty endpoints):"
kubectl get pods,svc -n "${NAMESPACE}" -o wide
echo
echo "Ask the triage UI:"
echo "  Why is my-nginx not running?"
echo "  Why is crashloop-test failing?"
echo "  Why does broken-service have no endpoints?"
