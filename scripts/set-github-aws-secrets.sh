#!/usr/bin/env bash
# Set GitHub Actions secrets used by .github/workflows/cd.yaml.
#
# Always sets:
#   AWS_ACCESS_KEY_ID
#   AWS_SECRET_ACCESS_KEY
#
# Optionally sets:
#   ECR_REPOSITORY   (must match the ECR repo name / create-ecr-repo.sh)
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
#   ./scripts/set-github-aws-secrets.sh ideaweaver-ai/Practical-Forward-Deployed-AI-Engineering-Book
#
# Values are never printed. This script does not read .env (keep AWS keys out of git).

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

prompt_required AWS_ACCESS_KEY_ID "AWS_ACCESS_KEY_ID" false
prompt_required AWS_SECRET_ACCESS_KEY "AWS_SECRET_ACCESS_KEY" true

SET_ECR_REPO=false
if [[ -n "${ECR_REPOSITORY:-}" ]]; then
  SET_ECR_REPO=true
  echo "ECR_REPOSITORY: (from env) — will be set as a GitHub secret"
else
  read -r -p "Also set ECR_REPOSITORY as a GitHub secret? [y/N]: " set_ecr
  case "${set_ecr}" in
    y|Y|yes|YES)
      SET_ECR_REPO=true
      while [[ -z "${ECR_REPOSITORY:-}" ]]; do
        read -r -p "ECR_REPOSITORY (e.g. k8s-triage-agent): " ECR_REPOSITORY
        if [[ -z "${ECR_REPOSITORY}" ]]; then
          echo "error: ECR_REPOSITORY is required when enabling this option" >&2
        fi
      done
      ;;
    *)
      echo "Skipping ECR_REPOSITORY secret."
      ;;
  esac
fi

echo "Setting secrets on ${REPO} ..."
printf '%s' "${AWS_ACCESS_KEY_ID}" | gh secret set AWS_ACCESS_KEY_ID --repo "${REPO}"
printf '%s' "${AWS_SECRET_ACCESS_KEY}" | gh secret set AWS_SECRET_ACCESS_KEY --repo "${REPO}"

if [[ "${SET_ECR_REPO}" == "true" ]]; then
  printf '%s' "${ECR_REPOSITORY}" | gh secret set ECR_REPOSITORY --repo "${REPO}"
  echo "Set ECR_REPOSITORY."
fi

echo "Done. Verifying names only (values stay hidden):"
gh secret list --repo "${REPO}" | grep -E 'AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|ECR_REPOSITORY' || true
