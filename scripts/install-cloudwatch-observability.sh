#!/usr/bin/env bash
# Enable AWS CloudWatch monitoring for an existing EKS cluster (lab).
#
# Does two things:
#   1) Turns on EKS *control plane* logs → CloudWatch Logs
#   2) Installs the amazon-cloudwatch-observability add-on (Container Insights
#      via OpenTelemetry + Fluent Bit for container logs)
#
# Prerequisites: aws CLI, eksctl, kubectl; cluster from create-eks-cluster.sh
#
# Usage:
#   ./scripts/install-cloudwatch-observability.sh
#   AWS_REGION=us-west-2 EKS_CLUSTER_NAME=k8s-triage ./scripts/install-cloudwatch-observability.sh

set -euo pipefail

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
need_cmd eksctl
need_cmd kubectl

echo "Install CloudWatch observability on an existing EKS cluster."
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

echo
echo "Cluster: ${CLUSTER_NAME}"
echo "Region:  ${AWS_REGION}"
echo
echo "This enables control-plane logs and the CloudWatch Observability add-on"
echo "(metrics + container logs → CloudWatch). Small ongoing CloudWatch cost."
read -r -p "Continue? [y/N]: " confirm
case "${confirm}" in
  y|Y|yes|YES) ;;
  *)
    echo "Aborted."
    exit 0
    ;;
esac

echo
echo "==> 1/4 Enable EKS control plane logging"
# Idempotent: update-cluster-config is fine if already enabled.
aws eks update-cluster-config \
  --name "${CLUSTER_NAME}" \
  --region "${AWS_REGION}" \
  --logging '{
    "clusterLogging": [{
      "types": ["api","audit","authenticator","controllerManager","scheduler"],
      "enabled": true
    }]
  }' >/dev/null || true

echo "  waiting for logging config to settle..."
# Logging updates put the cluster into UPDATING briefly.
for _ in $(seq 1 60); do
  STATUS="$(aws eks describe-cluster \
    --name "${CLUSTER_NAME}" \
    --region "${AWS_REGION}" \
    --query 'cluster.status' \
    --output text)"
  if [[ "${STATUS}" == "ACTIVE" ]]; then
    break
  fi
  sleep 5
done
echo "  cluster status: ${STATUS}"

echo
echo "==> 2/4 Attach CloudWatchAgentServerPolicy to node IAM role(s)"
# The Observability add-on agents commonly rely on node-role permissions in labs.
NODEGROUPS="$(aws eks list-nodegroups \
  --cluster-name "${CLUSTER_NAME}" \
  --region "${AWS_REGION}" \
  --query 'nodegroups[]' \
  --output text)"
for ng in ${NODEGROUPS}; do
  [[ -z "${ng}" || "${ng}" == "None" ]] && continue
  ROLE_ARN="$(aws eks describe-nodegroup \
    --cluster-name "${CLUSTER_NAME}" \
    --nodegroup-name "${ng}" \
    --region "${AWS_REGION}" \
    --query 'nodegroup.nodeRole' \
    --output text)"
  ROLE_NAME="${ROLE_ARN##*/}"
  echo "  nodegroup ${ng} → role ${ROLE_NAME}"
  aws iam attach-role-policy \
    --role-name "${ROLE_NAME}" \
    --policy-arn arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy \
    2>/dev/null && echo "    attached CloudWatchAgentServerPolicy" \
    || echo "    already attached (or attach skipped)"
done

# Karpenter node role (if present from Chapter 10).
KARPENTER_NODE_ROLE="KarpenterNodeRole-${CLUSTER_NAME}"
if aws iam get-role --role-name "${KARPENTER_NODE_ROLE}" >/dev/null 2>&1; then
  aws iam attach-role-policy \
    --role-name "${KARPENTER_NODE_ROLE}" \
    --policy-arn arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy \
    2>/dev/null && echo "  attached policy to ${KARPENTER_NODE_ROLE}" \
    || echo "  ${KARPENTER_NODE_ROLE}: already attached"
fi

echo
echo "==> 3/4 Install amazon-cloudwatch-observability add-on"
CONFIG='{"containerInsights":{"enabled":true},"agent":{"config":{"logs":{"metrics_collected":{"kubernetes":{"enhanced_container_insights":true}}}}}}'
# Prefer OpenTelemetry Container Insights when the API accepts it; fall back.
if aws eks describe-addon \
  --cluster-name "${CLUSTER_NAME}" \
  --addon-name amazon-cloudwatch-observability \
  --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "  add-on already present — updating configuration"
  aws eks update-addon \
    --cluster-name "${CLUSTER_NAME}" \
    --addon-name amazon-cloudwatch-observability \
    --region "${AWS_REGION}" \
    --configuration-values "${CONFIG}" \
    --resolve-conflicts OVERWRITE >/dev/null || true
else
  if ! aws eks create-addon \
    --cluster-name "${CLUSTER_NAME}" \
    --addon-name amazon-cloudwatch-observability \
    --region "${AWS_REGION}" \
    --configuration-values "${CONFIG}" \
    --resolve-conflicts OVERWRITE; then
    echo "  retrying with otelContainerInsights configuration..."
    aws eks create-addon \
      --cluster-name "${CLUSTER_NAME}" \
      --addon-name amazon-cloudwatch-observability \
      --region "${AWS_REGION}" \
      --configuration-values '{"otelContainerInsights":{"enabled":true}}' \
      --resolve-conflicts OVERWRITE
  fi
fi

echo "  waiting for add-on ACTIVE..."
aws eks wait addon-active \
  --cluster-name "${CLUSTER_NAME}" \
  --addon-name amazon-cloudwatch-observability \
  --region "${AWS_REGION}" || true

ADDON_STATUS="$(aws eks describe-addon \
  --cluster-name "${CLUSTER_NAME}" \
  --addon-name amazon-cloudwatch-observability \
  --region "${AWS_REGION}" \
  --query 'addon.status' \
  --output text 2>/dev/null || echo unknown)"
echo "  add-on status: ${ADDON_STATUS}"

echo
echo "==> 4/4 Show agent pods"
kubectl get pods -n amazon-cloudwatch -o wide 2>/dev/null \
  || kubectl get pods -A | grep -i cloudwatch || true

LOG_GROUP="/aws/containerinsights/${CLUSTER_NAME}/performance"
echo
echo "CloudWatch observability is enabled."
echo
echo "Console next steps:"
echo "  1) CloudWatch → Container Insights → select cluster ${CLUSTER_NAME}"
echo "  2) CloudWatch → Logs → log groups matching /aws/eks/${CLUSTER_NAME}/cluster"
echo "     and /aws/containerinsights/${CLUSTER_NAME}/..."
echo "  3) Metrics explorer / Container Insights dashboards (may take a few minutes"
echo "     after agents start before data appears)"
echo
echo "CLI sample:"
echo "  aws logs describe-log-groups --region ${AWS_REGION} --log-group-name-prefix /aws/eks/${CLUSTER_NAME}"
echo "  aws logs describe-log-groups --region ${AWS_REGION} --log-group-name-prefix /aws/containerinsights/${CLUSTER_NAME}"
