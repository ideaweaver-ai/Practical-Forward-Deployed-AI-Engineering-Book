#!/usr/bin/env bash
# Install Prometheus + Grafana on an existing EKS cluster (lab) via
# kube-prometheus-stack (Helm).
#
# Pattern:
#   - Namespace: monitoring
#   - Grafana Service type LoadBalancer (URL printed at the end)
#   - Lab-sized resources / 3-day retention (see deploy/monitoring/*-values.yaml)
#
# Prerequisites: aws CLI, helm, kubectl; cluster from create-eks-cluster.sh
# Recommendation: 1 × t3.xlarge (or Karpenter able to add a node) — the stack
# is heavier than Streamlit alone.
#
# Usage:
#   ./scripts/install-prometheus-grafana.sh
#   AWS_REGION=us-west-2 EKS_CLUSTER_NAME=k8s-triage ./scripts/install-prometheus-grafana.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VALUES="${ROOT}/deploy/monitoring/kube-prometheus-stack-values.yaml"
RELEASE_NAME="${PROM_RELEASE_NAME:-kube-prometheus-stack}"
NAMESPACE="${PROM_NAMESPACE:-monitoring}"
CHART_VERSION="${PROM_CHART_VERSION:-}" # empty = latest compatible from repo

prompt_with_default() {
  local var_name="$1"
  local label="$2"
  local default="$3"
  local current="${!var_name:-}"
  if [[ -n "${current}" ]]; then
    echo "${label}: ${current} (from env)"
    return 0
  fi
  local value=""
  read -r -p "${label} [${default}]: " value
  if [[ -z "${value}" ]]; then
    value="${default}"
  fi
  printf -v "${var_name}" '%s' "${value}"
}

need_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "error: $1 not found" >&2
    exit 1
  fi
}

need_cmd aws
need_cmd helm
need_cmd kubectl

echo "Install Prometheus + Grafana (kube-prometheus-stack) on EKS."
echo "Press Enter to accept the default shown in [brackets]."
echo
prompt_with_default AWS_REGION "AWS region" "us-west-2"
prompt_with_default EKS_CLUSTER_NAME "EKS cluster name" "k8s-triage"

export AWS_DEFAULT_REGION="${AWS_REGION}"
CLUSTER_NAME="${EKS_CLUSTER_NAME}"

if ! aws eks describe-cluster --name "${CLUSTER_NAME}" --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "error: cluster ${CLUSTER_NAME} not found in ${AWS_REGION}" >&2
  echo "Create it first: ./scripts/create-eks-cluster.sh" >&2
  exit 1
fi

aws eks update-kubeconfig --name "${CLUSTER_NAME}" --region "${AWS_REGION}" >/dev/null

if [[ ! -f "${VALUES}" ]]; then
  echo "error: values file missing: ${VALUES}" >&2
  exit 1
fi

echo
echo "Cluster:  ${CLUSTER_NAME}"
echo "Region:   ${AWS_REGION}"
echo "Release:  ${RELEASE_NAME}"
echo "Namespace:${NAMESPACE}"
echo "Values:   ${VALUES}"
echo
echo "Grafana default password in values: triage-lab (change after login)."
read -r -p "Continue? [y/N]: " confirm
case "${confirm}" in
  y|Y|yes|YES) ;;
  *)
    echo "Aborted."
    exit 0
    ;;
esac

echo
echo "==> 1/3 Add prometheus-community Helm repo"
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update prometheus-community

echo
echo "==> 2/3 Install / upgrade kube-prometheus-stack"
HELM_ARGS=(
  upgrade --install "${RELEASE_NAME}" prometheus-community/kube-prometheus-stack
  --namespace "${NAMESPACE}"
  --create-namespace
  --values "${VALUES}"
  --wait
  --timeout 15m
)
if [[ -n "${CHART_VERSION}" ]]; then
  HELM_ARGS+=(--version "${CHART_VERSION}")
fi
helm "${HELM_ARGS[@]}"

echo
echo "==> 3/3 Wait for Grafana LoadBalancer hostname"
SVC="${RELEASE_NAME}-grafana"
echo "Waiting for Service/${SVC} EXTERNAL-IP..."
LB=""
for i in $(seq 1 36); do
  LB="$(kubectl -n "${NAMESPACE}" get svc "${SVC}" \
    -o jsonpath='{.status.loadBalancer.ingress[0].hostname}{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)"
  if [[ -n "${LB}" ]]; then
    break
  fi
  echo "  attempt ${i}/36: not ready yet"
  sleep 5
done

echo
kubectl -n "${NAMESPACE}" get pods,svc -o wide
echo

if [[ -z "${LB}" ]]; then
  echo "LoadBalancer hostname not ready yet. Check:"
  echo "  kubectl -n ${NAMESPACE} get svc ${SVC}"
  exit 0
fi

URL="http://${LB}"
echo "=========================================="
echo "Grafana URL:  ${URL}"
echo "Username:     admin"
echo "Password:     triage-lab   (from values file — change it)"
echo "=========================================="
echo
echo "Useful dashboards after login:"
echo "  - Kubernetes / Compute Resources / Cluster"
echo "  - Kubernetes / Compute Resources / Namespace (Pods)"
echo "  - Node Exporter / Nodes"
echo
echo "Prometheus UI (port-forward, optional):"
echo "  kubectl -n ${NAMESPACE} port-forward svc/${RELEASE_NAME}-prometheus 9090:9090"
echo
echo "Uninstall later:"
echo "  helm uninstall ${RELEASE_NAME} -n ${NAMESPACE}"
echo "  kubectl delete namespace ${NAMESPACE}"
