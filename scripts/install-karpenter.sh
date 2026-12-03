#!/usr/bin/env bash
# Install Karpenter on an existing EKS cluster (lab).
#
# Pattern:
#   - Keep the managed node group (triage-ng) as the *bootstrap* node where
#     Karpenter itself runs (never run Karpenter on Karpenter-managed nodes).
#   - Karpenter adds/removes extra nodes when pods are Pending / idle.
#
# Prerequisites: aws CLI, eksctl, helm, kubectl; cluster already created
# (./scripts/create-eks-cluster.sh) with OIDC.
#
# Usage:
#   ./scripts/install-karpenter.sh
# Non-interactive:
#   AWS_REGION=us-west-2 EKS_CLUSTER_NAME=k8s-triage ./scripts/install-karpenter.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

KARPENTER_NAMESPACE="${KARPENTER_NAMESPACE:-kube-system}"
# Pin a current Karpenter release; bump when upgrading the lab.
KARPENTER_VERSION="${KARPENTER_VERSION:-1.15.3}"
AWS_PARTITION="${AWS_PARTITION:-aws}"
ENABLE_ZONAL_SHIFT="${ENABLE_ZONAL_SHIFT:-false}"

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
need_cmd helm
need_cmd kubectl
need_cmd curl

echo "Install Karpenter on an existing EKS cluster (lab)."
echo "Press Enter to accept the default shown in [brackets]."
echo
prompt_with_default AWS_REGION "AWS region" "us-west-2"
prompt_with_default EKS_CLUSTER_NAME "EKS cluster name" "k8s-triage"

export AWS_DEFAULT_REGION="${AWS_REGION}"
CLUSTER_NAME="${EKS_CLUSTER_NAME}"
AWS_ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
TEMPOUT="$(mktemp)"
trap 'rm -f "${TEMPOUT}"' EXIT

if ! aws eks describe-cluster --name "${CLUSTER_NAME}" --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "error: cluster ${CLUSTER_NAME} not found in ${AWS_REGION}" >&2
  exit 1
fi

aws eks update-kubeconfig --name "${CLUSTER_NAME}" --region "${AWS_REGION}" >/dev/null

echo
echo "Cluster:           ${CLUSTER_NAME}"
echo "Region:            ${AWS_REGION}"
echo "Account:           ${AWS_ACCOUNT_ID}"
echo "Karpenter version: ${KARPENTER_VERSION}"
echo "Namespace:         ${KARPENTER_NAMESPACE}"
echo
echo "This will create IAM (CloudFormation), tag subnets/SGs, install Helm chart,"
echo "and apply NodePool + EC2NodeClass. Extra EC2 nodes = extra cost."
read -r -p "Continue? [y/N]: " confirm
case "${confirm}" in
  y|Y|yes|YES) ;;
  *)
    echo "Aborted."
    exit 0
    ;;
esac

echo
echo "==> 1/7 CloudFormation IAM + interruption queue"
curl -fsSL \
  "https://raw.githubusercontent.com/aws/karpenter-provider-aws/v${KARPENTER_VERSION}/website/content/en/preview/getting-started/getting-started-with-karpenter/cloudformation.yaml" \
  > "${TEMPOUT}"
aws cloudformation deploy \
  --stack-name "Karpenter-${CLUSTER_NAME}" \
  --template-file "${TEMPOUT}" \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides "ClusterName=${CLUSTER_NAME}" \
  --region "${AWS_REGION}"

# Spot service-linked role (safe if it already exists).
aws iam create-service-linked-role --aws-service-name spot.amazonaws.com 2>/dev/null || true

echo
echo "==> 2/7 Tag subnets + cluster security group (karpenter.sh/discovery=${CLUSTER_NAME})"
SUBNETS="$(aws eks describe-cluster \
  --name "${CLUSTER_NAME}" \
  --region "${AWS_REGION}" \
  --query 'cluster.resourcesVpcConfig.subnetIds[]' \
  --output text)"
for subnet in ${SUBNETS}; do
  [[ -z "${subnet}" ]] && continue
  aws ec2 create-tags \
    --region "${AWS_REGION}" \
    --resources "${subnet}" \
    --tags "Key=karpenter.sh/discovery,Value=${CLUSTER_NAME}"
  echo "  tagged subnet ${subnet}"
done

CLUSTER_SG="$(aws eks describe-cluster \
  --name "${CLUSTER_NAME}" \
  --region "${AWS_REGION}" \
  --query 'cluster.resourcesVpcConfig.clusterSecurityGroupId' \
  --output text)"
aws ec2 create-tags \
  --region "${AWS_REGION}" \
  --resources "${CLUSTER_SG}" \
  --tags "Key=karpenter.sh/discovery,Value=${CLUSTER_NAME}"
echo "  tagged cluster SG ${CLUSTER_SG}"

echo
echo "==> 3/7 Allow Karpenter nodes to join (IAM identity mapping / access entry)"
NODE_ROLE_ARN="arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:role/KarpenterNodeRole-${CLUSTER_NAME}"
if eksctl get iamidentitymapping --cluster "${CLUSTER_NAME}" --region "${AWS_REGION}" 2>/dev/null \
  | grep -q "KarpenterNodeRole-${CLUSTER_NAME}"; then
  echo "  identity mapping already present"
else
  eksctl create iamidentitymapping \
    --cluster "${CLUSTER_NAME}" \
    --region "${AWS_REGION}" \
    --arn "${NODE_ROLE_ARN}" \
    --username "system:node:{{EC2PrivateDNSName}}" \
    --group system:bootstrappers \
    --group system:nodes \
    || aws eks create-access-entry \
         --cluster-name "${CLUSTER_NAME}" \
         --region "${AWS_REGION}" \
         --principal-arn "${NODE_ROLE_ARN}" \
         --type EC2_LINUX
fi

echo
echo "==> 4/7 Ensure eks-pod-identity-agent addon"
if aws eks describe-addon \
  --cluster-name "${CLUSTER_NAME}" \
  --addon-name eks-pod-identity-agent \
  --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "  addon already installed"
else
  aws eks create-addon \
    --cluster-name "${CLUSTER_NAME}" \
    --addon-name eks-pod-identity-agent \
    --region "${AWS_REGION}"
  aws eks wait addon-active \
    --cluster-name "${CLUSTER_NAME}" \
    --addon-name eks-pod-identity-agent \
    --region "${AWS_REGION}"
fi

echo
echo "==> 5/7 Pod Identity association for karpenter controller"
POLICY_ARNS=(
  "arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:policy/KarpenterControllerNodeLifecyclePolicy-${CLUSTER_NAME}"
  "arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:policy/KarpenterControllerIAMIntegrationPolicy-${CLUSTER_NAME}"
  "arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:policy/KarpenterControllerEKSIntegrationPolicy-${CLUSTER_NAME}"
  "arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:policy/KarpenterControllerInterruptionPolicy-${CLUSTER_NAME}"
  "arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:policy/KarpenterControllerResourceDiscoveryPolicy-${CLUSTER_NAME}"
)
# Zonal-shift policy may exist depending on CFN version.
ZONAL_POLICY="arn:${AWS_PARTITION}:iam::${AWS_ACCOUNT_ID}:policy/KarpenterControllerZonalShiftPolicy-${CLUSTER_NAME}"
if aws iam get-policy --policy-arn "${ZONAL_POLICY}" >/dev/null 2>&1; then
  POLICY_ARNS+=("${ZONAL_POLICY}")
fi

if eksctl get podidentityassociation --cluster "${CLUSTER_NAME}" --region "${AWS_REGION}" 2>/dev/null \
  | grep -q "karpenter"; then
  echo "  pod identity association already present"
else
  eksctl create podidentityassociation \
    --cluster "${CLUSTER_NAME}" \
    --region "${AWS_REGION}" \
    --namespace "${KARPENTER_NAMESPACE}" \
    --service-account-name karpenter \
    --create-service-account \
    --role-name "${CLUSTER_NAME}-karpenter" \
    --permission-policy-arns "$(IFS=,; echo "${POLICY_ARNS[*]}")"
fi

echo
echo "==> 6/7 Helm install Karpenter ${KARPENTER_VERSION}"
helm registry logout public.ecr.aws 2>/dev/null || true
# replicas=1: default chart wants 2 pods with zone topology spread. Our lab
# has a single managed bootstrap node, so the 2nd pod stays Pending forever
# and helm --wait hangs until timeout.
helm upgrade --install karpenter oci://public.ecr.aws/karpenter/karpenter \
  --version "${KARPENTER_VERSION}" \
  --namespace "${KARPENTER_NAMESPACE}" \
  --create-namespace \
  --set "settings.clusterName=${CLUSTER_NAME}" \
  --set "settings.interruptionQueue=${CLUSTER_NAME}" \
  --set "settings.enableZonalShift=${ENABLE_ZONAL_SHIFT}" \
  --set replicas=1 \
  --set controller.resources.requests.cpu=200m \
  --set controller.resources.requests.memory=256Mi \
  --set controller.resources.limits.cpu=1 \
  --set controller.resources.limits.memory=1Gi \
  --set serviceAccount.create=false \
  --set serviceAccount.name=karpenter \
  --wait \
  --timeout 10m

echo
echo "==> 7/7 Apply EC2NodeClass + NodePool"
sed "s/__CLUSTER_NAME__/${CLUSTER_NAME}/g" \
  "${ROOT}/deploy/karpenter/ec2nodeclass.yaml" | kubectl apply -f -
kubectl apply -f "${ROOT}/deploy/karpenter/nodepool.yaml"

echo
echo "Waiting for Karpenter controller..."
kubectl -n "${KARPENTER_NAMESPACE}" rollout status deployment/karpenter --timeout=180s || true
kubectl get nodepool,ec2nodeclass
kubectl get nodes -o wide

echo
echo "Karpenter is installed."
echo
echo "How this lab is meant to work:"
echo "  - Managed nodegroup (triage-ng) stays up → runs Karpenter + system pods"
echo "  - When pods are Pending (not enough CPU/memory), Karpenter launches nodes"
echo "  - When nodes empty, consolidation removes them (after consolidateAfter)"
echo
echo "Demo scale-up (optional):"
echo "  ./scripts/demo-karpenter-scale.sh"
echo
echo "Watch:"
echo "  kubectl get nodes -w"
echo "  kubectl logs -n ${KARPENTER_NAMESPACE} -l app.kubernetes.io/name=karpenter -f"
