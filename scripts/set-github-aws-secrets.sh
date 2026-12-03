#!/usr/bin/env bash
# Set GitHub Actions secrets used by .github/workflows/cd.yaml.
#
# Always sets:
#   AWS_ACCESS_KEY_ID
#   AWS_SECRET_ACCESS_KEY
#
# Optionally sets (prompted):
#   ECR_REPOSITORY
#   EKS_CLUSTER_NAME
#   OPENAI_API_KEY
#
# Prerequisites:
#   - gh CLI installed and authenticated:  gh auth login
#   - permission to manage Actions secrets on the repo
#
# Usage (from repo root):
#   export AWS_ACCESS_KEY_ID=AKIA...
#   export AWS_SECRET_ACCESS_KEY=...
#   ./scripts/set-github-aws-secrets.sh
#
# Or pass a repo explicitly:
#   ./scripts/set-github-aws-secrets.sh owner/repo

set -euo pipefail

REPO="${1:-}"
if [[ -z "${REPO}" ]]; then
  REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
fi

prompt_required() {
  local var_name="$1"
  local label="$2"
  local secret="${3:-false}"
  local current="${!var_name:-}"
  if [[ -n "${current}" ]]; then
    echo "${label}: (from env)"
    return 0
  fi
  local value=""
  while [[ -z "${value}" ]]; do
    if [[ "${secret}" == "true" ]]; then
      read -r -s -p "${label}: " value
      echo
    else
      read -r -p "${label}: " value
    fi
    if [[ -z "${value}" ]]; then
      echo "error: ${label} is required" >&2
    fi
  done
  printf -v "${var_name}" '%s' "${value}"
}

ask_optional_secret() {
  # $1 = VAR name, $2 = prompt question, $3 = value prompt,
  # $4 = is_secret (true/false), $5 = optional default (empty = required)
  local var_name="$1"
  local question="$2"
  local value_label="$3"
  local is_secret="${4:-false}"
  local default="${5:-}"
  local current="${!var_name:-}"
  if [[ -n "${current}" ]]; then
    echo "${var_name}: (from env) — will be set as a GitHub secret"
    printf -v "SET_${var_name}" '%s' "true"
    return 0
  fi
  local ans=""
  read -r -p "${question} [y/N]: " ans
  case "${ans}" in
    y|Y|yes|YES)
      printf -v "SET_${var_name}" '%s' "true"
      local value=""
      local prompt_label="${value_label}"
      if [[ -n "${default}" ]]; then
        prompt_label="${value_label} [${default}]"
      fi
      while [[ -z "${value}" ]]; do
        if [[ "${is_secret}" == "true" ]]; then
          read -r -s -p "${prompt_label}: " value
          echo
        else
          read -r -p "${prompt_label}: " value
        fi
        if [[ -z "${value}" && -n "${default}" ]]; then
          value="${default}"
        fi
        if [[ -z "${value}" ]]; then
          echo "error: ${value_label} is required when enabling this option" >&2
        fi
      done
      printf -v "${var_name}" '%s' "${value}"
      ;;
    *)
      printf -v "SET_${var_name}" '%s' "false"
      echo "Skipping ${var_name}."
      ;;
  esac
}

prompt_required AWS_ACCESS_KEY_ID "AWS_ACCESS_KEY_ID" false
prompt_required AWS_SECRET_ACCESS_KEY "AWS_SECRET_ACCESS_KEY" true

ask_optional_secret ECR_REPOSITORY \
  "Also set ECR_REPOSITORY as a GitHub secret?" \
  "ECR_REPOSITORY" \
  false \
  "k8s-triage-agent"

ask_optional_secret EKS_CLUSTER_NAME \
  "Also set EKS_CLUSTER_NAME as a GitHub secret?" \
  "EKS_CLUSTER_NAME" \
  false \
  "k8s-triage"

ask_optional_secret OPENAI_API_KEY \
  "Also set OPENAI_API_KEY as a GitHub secret (required for EKS deploy)?" \
  "OPENAI_API_KEY" \
  true

echo "Setting secrets on ${REPO} ..."
printf '%s' "${AWS_ACCESS_KEY_ID}" | gh secret set AWS_ACCESS_KEY_ID --repo "${REPO}"
printf '%s' "${AWS_SECRET_ACCESS_KEY}" | gh secret set AWS_SECRET_ACCESS_KEY --repo "${REPO}"

if [[ "${SET_ECR_REPOSITORY}" == "true" ]]; then
  printf '%s' "${ECR_REPOSITORY}" | gh secret set ECR_REPOSITORY --repo "${REPO}"
  echo "Set ECR_REPOSITORY."
fi
if [[ "${SET_EKS_CLUSTER_NAME}" == "true" ]]; then
  printf '%s' "${EKS_CLUSTER_NAME}" | gh secret set EKS_CLUSTER_NAME --repo "${REPO}"
  echo "Set EKS_CLUSTER_NAME."
fi
if [[ "${SET_OPENAI_API_KEY}" == "true" ]]; then
  printf '%s' "${OPENAI_API_KEY}" | gh secret set OPENAI_API_KEY --repo "${REPO}"
  echo "Set OPENAI_API_KEY."
fi

echo "Done. Verifying names only (values stay hidden):"
gh secret list --repo "${REPO}" \
  | grep -E 'AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|ECR_REPOSITORY|EKS_CLUSTER_NAME|OPENAI_API_KEY' \
  || true
