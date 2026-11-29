#!/usr/bin/env bash
# Sanity-check that the lab cluster has the expected failure scenarios.
#
# Usage (from the repo root):
#   ./kind/scripts/verify.sh
set -euo pipefail

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "error: required command not found: $1" >&2
    exit 1
  fi
}

need kubectl

CTX="$(kubectl config current-context 2>/dev/null || true)"
if [[ "${CTX}" != "kind-kind" && "${CTX}" != kind-* ]]; then
  echo "warning: current context is '${CTX:-<none>}' (expected kind-kind)" >&2
fi

echo "context: ${CTX}"
echo
kubectl get nodes
echo
kubectl get pods,svc -n default -o wide
echo

fail=0

check_pod_phase_or_reason() {
  local name="$1"
  local needle="$2"
  local line
  line="$(kubectl get pod "${name}" -n default -o wide --no-headers 2>/dev/null || true)"
  if [[ -z "${line}" ]]; then
    echo "FAIL: pod '${name}' not found"
    fail=1
    return
  fi
  if echo "${line}" | grep -qiE "${needle}"; then
    echo "OK:   pod '${name}' matches /${needle}/"
  else
    echo "FAIL: pod '${name}' did not match /${needle}/ — got: ${line}"
    fail=1
  fi
}

check_pod_phase_or_reason crashloop-test "CrashLoopBackOff|Error|Running"
check_pod_phase_or_reason my-nginx "ImagePullBackOff|ErrImagePull"
check_pod_phase_or_reason web-backend "Running"

if kubectl get svc broken-service -n default >/dev/null 2>&1; then
  eps="$(kubectl get endpoints broken-service -n default -o jsonpath='{.subsets[*].addresses[*].ip}' 2>/dev/null || true)"
  if [[ -z "${eps}" ]]; then
    echo "OK:   service 'broken-service' has empty endpoints"
  else
    echo "FAIL: service 'broken-service' unexpectedly has endpoints: ${eps}"
    fail=1
  fi
else
  echo "FAIL: service 'broken-service' not found"
  fail=1
fi

echo
if [[ "${fail}" -ne 0 ]]; then
  echo "Lab verification failed. Re-run: ./kind/scripts/reset.sh"
  exit 1
fi
echo "Lab verification passed."
