#!/usr/bin/env bash
# Tear down the triage lab EKS cluster and related Chapter 10–11 add-ons.
#
# Best-effort cleanup (ignored if missing):
#   - Karpenter inflate demo Deployment
#   - Prometheus / Grafana (kube-prometheus-stack)
#   - CloudWatch Observability add-on
#   - Karpenter Helm release + NodePool / EC2NodeClass + CFN stack
# Then:
#   - eksctl delete cluster
#
# Does NOT delete the ECR repository or CloudWatch log groups (optional leftovers).
#
# Prerequisites: aws CLI, eksctl; kubectl + helm recommended for add-on cleanup
#
# Usage:
#   ./scripts/delete-eks-cluster.sh
#
# Non-interactive:
#   AWS_REGION=us-west-2 EKS_CLUSTER_NAME=k8s-triage CONFIRM=yes \
#     ./scripts/delete-eks-cluster.sh
#
# Skip in-cluster add-on cleanup (only delete the cluster + Karpenter CFN):
#   SKIP_ADDONS=1 ./scripts/delete-eks-cluster.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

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

have_cmd() {
  command -v "$1" >/dev/null 2>&1
}

need_cmd aws
need_cmd eksctl

echo "Delete the triage lab EKS cluster (and optional monitoring / Karpenter)."
echo "Press Enter to accept the default shown in [brackets]."
echo

prompt_with_default AWS_REGION "AWS region" "us-west-2"
prompt_with_default EKS_CLUSTER_NAME "EKS cluster name" "k8s-triage"

export AWS_DEFAULT_REGION="${AWS_REGION}"
CLUSTER_NAME="${EKS_CLUSTER_NAME}"
KARPENTER_STACK="Karpenter-${CLUSTER_NAME}"
SKIP_ADDONS="${SKIP_ADDONS:-0}"

echo
echo "Region:          ${AWS_REGION}"
echo "Cluster:         ${CLUSTER_NAME}"
echo "Karpenter CFN:   ${KARPENTER_STACK}"
echo "Skip add-ons:    ${SKIP_ADDONS}"
echo
echo "This DELETES the cluster, nodes, LoadBalancers created by Services,"
echo "and related lab add-ons. ECR images and CloudWatch log groups are kept."
echo

if [[ "${CONFIRM:-}" =~ ^(y|Y|yes|YES)$ ]]; then
  echo "Confirm: yes (from env CONFIRM)"
else
  read -r -p "Type the cluster name (${CLUSTER_NAME}) to confirm: " typed
  if [[ "${typed}" != "${CLUSTER_NAME}" ]]; then
    echo "Aborted (name did not match)."
    exit 0
  fi
fi

if ! aws eks describe-cluster \
  --name "${CLUSTER_NAME}" \
  --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "Cluster ${CLUSTER_NAME} not found in ${AWS_REGION}."
  echo "Will still try to delete Karpenter CloudFormation stack if present."
else
  if [[ "${SKIP_ADDONS}" != "1" ]]; then
    if have_cmd kubectl; then
      echo "==> Updating kubeconfig"
      aws eks update-kubeconfig \
        --name "${CLUSTER_NAME}" \
        --region "${AWS_REGION}" >/dev/null || true

      echo "==> Removing Karpenter inflate demo (if any)"
      kubectl delete deployment inflate -n default --ignore-not-found 2>/dev/null || true

      if have_cmd helm; then
        echo "==> Uninstalling Prometheus / Grafana"
        helm uninstall kube-prometheus-stack -n monitoring 2>/dev/null || true
        kubectl delete namespace monitoring --ignore-not-found --wait=false 2>/dev/null || true

        echo "==> Uninstalling Karpenter"
        kubectl delete -f "${ROOT}/deploy/karpenter/nodepool.yaml" --ignore-not-found 2>/dev/null || true
        kubectl delete ec2nodeclass triage-default --ignore-not-found 2>/dev/null || true
        helm uninstall karpenter -n kube-system 2>/dev/null || true
      else
        echo "warn: helm not found — skipping Helm uninstalls" >&2
      fi
    else
      echo "warn: kubectl not found — skipping in-cluster add-on cleanup" >&2
    fi

    echo "==> Deleting CloudWatch Observability add-on (if present)"
    aws eks delete-addon \
      --cluster-name "${CLUSTER_NAME}" \
      --addon-name amazon-cloudwatch-observability \
      --region "${AWS_REGION}" 2>/dev/null || true
  else
    echo "==> Skipping in-cluster add-on cleanup (SKIP_ADDONS=1)"
  fi

  echo "==> Deleting EKS cluster (eksctl; often 10–20 minutes)"
  eksctl delete cluster \
    --name "${CLUSTER_NAME}" \
    --region "${AWS_REGION}" \
    --wait
  echo "Cluster deleted."
fi

echo "==> Deleting Karpenter CloudFormation stack (if present)"
if aws cloudformation describe-stacks \
  --stack-name "${KARPENTER_STACK}" \
  --region "${AWS_REGION}" >/dev/null 2>&1; then
  aws cloudformation delete-stack \
    --stack-name "${KARPENTER_STACK}" \
    --region "${AWS_REGION}"
  echo "Waiting for ${KARPENTER_STACK} to delete..."
  aws cloudformation wait stack-delete-complete \
    --stack-name "${KARPENTER_STACK}" \
    --region "${AWS_REGION}" \
    || echo "warn: CFN wait finished with issues — check AWS console for ${KARPENTER_STACK}" >&2
else
  echo "No stack named ${KARPENTER_STACK}."
fi

echo
echo "Done."
echo "Optional leftovers (not removed by this script):"
echo "  - ECR repository / images"
echo "  - CloudWatch log groups (/aws/eks/${CLUSTER_NAME}/..., /aws/containerinsights/...)"
echo "  - kubeconfig context pointing at the deleted cluster"
echo
echo "Recreate later with: ./scripts/create-eks-cluster.sh"
