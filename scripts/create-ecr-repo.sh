#!/usr/bin/env bash
# Create an Amazon ECR repository used by .github/workflows/cd.yaml
# (idempotent: succeeds if the repo already exists).
#
# Prerequisites:
#   - AWS CLI v2 installed and configured (env vars, shared credentials, or SSO)
#   - IAM permission: ecr:CreateRepository, ecr:DescribeRepositories,
#     ecr:PutLifecyclePolicy
#
# Usage (from repo root):
#   ./scripts/create-ecr-repo.sh
#
# Non-interactive (CI / automation): set the env vars before running:
#   AWS_REGION=us-west-2 ECR_REPOSITORY=k8s-triage-agent ./scripts/create-ecr-repo.sh
#
# Optional:
#   ECR_SCAN_ON_PUSH=true     # default true — scan images on push
#   ECR_IMMUTABLE_TAGS=false  # default false — allow retagging :latest

set -euo pipefail

# Lab defaults (press Enter to accept).
DEFAULT_AWS_REGION="us-west-2"
DEFAULT_ECR_REPOSITORY="k8s-triage-agent"

prompt_with_default() {
  # $1 = env var name, $2 = prompt label, $3 = default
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

prompt_optional_bool() {
  # $1 = env var name, $2 = prompt label, $3 = default (true|false)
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
  case "${value}" in
    true|false) ;;
    y|Y|yes|YES) value=true ;;
    n|N|no|NO) value=false ;;
    *)
      echo "error: ${label} must be true or false" >&2
      exit 1
      ;;
  esac
  printf -v "${var_name}" '%s' "${value}"
}

if ! command -v aws >/dev/null 2>&1; then
  echo "error: aws CLI not found. Install AWS CLI v2 first." >&2
  exit 1
fi

echo "Create (or reuse) an ECR repository for the triage CD image."
echo "Press Enter to accept the default shown in [brackets]."
echo

prompt_with_default AWS_REGION "AWS region" "${DEFAULT_AWS_REGION}"
prompt_with_default ECR_REPOSITORY "ECR repository name" "${DEFAULT_ECR_REPOSITORY}"
prompt_optional_bool ECR_SCAN_ON_PUSH "Scan images on push (true/false)" true
prompt_optional_bool ECR_IMMUTABLE_TAGS "Immutable image tags (true/false)" false

echo
echo "Region:     ${AWS_REGION}"
echo "Repository: ${ECR_REPOSITORY}"
echo "Scan on push: ${ECR_SCAN_ON_PUSH}"
echo "Tag mutability: $([[ "${ECR_IMMUTABLE_TAGS}" == "true" ]] && echo IMMUTABLE || echo MUTABLE)"
read -r -p "Continue? [y/N]: " confirm
case "${confirm}" in
  y|Y|yes|YES) ;;
  *)
    echo "Aborted."
    exit 0
    ;;
esac

if aws ecr describe-repositories \
  --repository-names "${ECR_REPOSITORY}" \
  --region "${AWS_REGION}" >/dev/null 2>&1; then
  echo "ECR repository already exists."
else
  echo "Creating ECR repository..."
  TAG_MUTABILITY="MUTABLE"
  if [[ "${ECR_IMMUTABLE_TAGS}" == "true" ]]; then
    TAG_MUTABILITY="IMMUTABLE"
  fi

  SCAN_ARG="scanOnPush=${ECR_SCAN_ON_PUSH}"
  aws ecr create-repository \
    --repository-name "${ECR_REPOSITORY}" \
    --region "${AWS_REGION}" \
    --image-tag-mutability "${TAG_MUTABILITY}" \
    --image-scanning-configuration "${SCAN_ARG}" \
    --encryption-configuration encryptionType=AES256 \
    >/dev/null
  echo "Created."
fi

# Expire dangling untagged layers after 7 days (PutLifecyclePolicy overwrites).
aws ecr put-lifecycle-policy \
  --repository-name "${ECR_REPOSITORY}" \
  --region "${AWS_REGION}" \
  --lifecycle-policy-text '{
    "rules": [
      {
        "rulePriority": 1,
        "description": "Expire untagged after 7 days",
        "selection": {
          "tagStatus": "untagged",
          "countType": "sinceImagePushed",
          "countUnit": "days",
          "countNumber": 7
        },
        "action": { "type": "expire" }
      }
    ]
  }' >/dev/null

URI="$(aws ecr describe-repositories \
  --repository-names "${ECR_REPOSITORY}" \
  --region "${AWS_REGION}" \
  --query 'repositories[0].repositoryUri' \
  --output text)"

echo "URI: ${URI}"
echo "Login example:"
echo "  aws ecr get-login-password --region ${AWS_REGION} \\"
echo "    | docker login --username AWS --password-stdin ${URI%%/*}"
echo
echo "Remember: .github/workflows/cd.yaml must use the same AWS_REGION and ECR_REPOSITORY."
