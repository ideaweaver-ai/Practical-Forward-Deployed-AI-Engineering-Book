#!/usr/bin/env bash
# Create a small Amazon EKS cluster (1 managed node) for the triage agent.
# Idempotent: if the cluster already exists, prints how to update kubeconfig.
#
# Prerequisites:
#   - aws CLI v2 configured
#   - eksctl (https://eksctl.io/)
#   - kubectl (optional here; required to use the cluster afterward)
#
# Usage:
#   ./scripts/create-eks-cluster.sh
#
# Non-interactive:
#   AWS_REGION=us-west-2 EKS_CLUSTER_NAME=k8s-triage \
#   EKS_NODE_TYPE=t3.xlarge EKS_K8S_VERSION=1.37 \
#   ./scripts/create-eks-cluster.sh
#
# Node sizing note:
#   The Streamlit + LangGraph image (LangChain, Guardrails, kubectl) plus EKS
#   system pods needs headroom. t3.xlarge (4 vCPU / 16 GiB) is a solid lab size
#   for a single-node cluster. Smaller (t3.large) often OOMs under load.

set -euo pipefail

prompt_required() {
  local var_name="$1"
  local label="$2"
  local current="${!var_name:-}"
  if [[ -n "${current}" ]]; then
    echo "${label}: ${current} (from env)"
    return 0
  fi
  local value=""
  while [[ -z "${value}" ]]; do
    read -r -p "${label}: " value
    if [[ -z "${value}" ]]; then
      echo "error: ${label} is required" >&2
    fi
  done
  printf -v "${var_name}" '%s' "${value}"
}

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

if ! command -v aws >/dev/null 2>&1; then
  echo "error: aws CLI not found" >&2
  exit 1
fi
if ! command -v eksctl >/dev/null 2>&1; then
  echo "error: eksctl not found. Install from https://eksctl.io/" >&2
  exit 1
fi

echo "Create a 1-node EKS cluster for the triage agent workload."
echo

prompt_required AWS_REGION "AWS region (e.g. us-west-2)"
prompt_required EKS_CLUSTER_NAME "EKS cluster name (e.g. k8s-triage)"
prompt_with_default EKS_NODE_TYPE "EC2 node type (lab recommendation: t3.xlarge)" "t3.xlarge"
prompt_with_default EKS_K8S_VERSION "Kubernetes version" "1.37"
prompt_with_default EKS_NODE_VOLUME_GB "Node root volume GiB" "50"

echo
echo "Region:          ${AWS_REGION}"
echo "Cluster:         ${EKS_CLUSTER_NAME}"
echo "Nodes:           1 × ${EKS_NODE_TYPE}"
echo "Kubernetes:      ${EKS_K8S_VERSION}"
echo "Node volume:     ${EKS_NODE_VOLUME_GB} GiB"
echo
echo "This usually takes 15–20 minutes."
read -r -p "Continue? [y/N]: " confirm
case "${confirm}" in
  y|Y|yes|YES) ;;
  *)
    echo "Aborted."
    exit 0
    ;;
esac

if aws eks describe-cluster \
  --name "${EKS_CLUSTER_NAME}" \
  --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "Cluster already exists: ${EKS_CLUSTER_NAME}"
else
  echo "Creating cluster (managed nodegroup, 1 node)..."
  eksctl create cluster \
    --name "${EKS_CLUSTER_NAME}" \
    --region "${AWS_REGION}" \
    --version "${EKS_K8S_VERSION}" \
    --with-oidc \
    --managed \
    --nodegroup-name "triage-ng" \
    --nodes 1 \
    --nodes-min 1 \
    --nodes-max 1 \
    --node-type "${EKS_NODE_TYPE}" \
    --node-volume-size "${EKS_NODE_VOLUME_GB}" \
    --asg-access \
    --full-ecr-access \
    --alb-ingress-access
  echo "Created."
fi

echo "Updating kubeconfig..."
aws eks update-kubeconfig \
  --name "${EKS_CLUSTER_NAME}" \
  --region "${AWS_REGION}"

if command -v kubectl >/dev/null 2>&1; then
  echo
  echo "Nodes:"
  kubectl get nodes -o wide || true
fi

echo
echo "Next:"
echo "  1) Store the cluster name as a GitHub secret (EKS_CLUSTER_NAME):"
echo "       ./scripts/set-github-aws-secrets.sh"
echo "  2) Ensure ECR_REPOSITORY / AWS keys / OPENAI_API_KEY secrets exist"
echo "  3) Run the CD Pipeline workflow (build→ECR→deploy to EKS)"
echo "  4) Optional — Karpenter node autoscaling on this cluster:"
echo "       ./scripts/install-karpenter.sh"
echo "  5) Optional — monitoring:"
echo "       ./scripts/install-cloudwatch-observability.sh"
echo "       ./scripts/install-prometheus-grafana.sh"
echo
echo "Remember: .github/workflows/cd.yaml AWS_REGION must match ${AWS_REGION}."
