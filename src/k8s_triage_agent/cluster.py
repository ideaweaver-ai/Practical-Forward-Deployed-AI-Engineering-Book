"""
Cluster helpers for the Kubernetes triage agent.

Uses the current kubectl context (expected: kind-kind). Tools are namespace-
scoped: only ALLOWED_NAMESPACES can be inspected. kube-system is readable for
context but the agent prompts discourage mutating it; v1 tools are read-only.
"""

from __future__ import annotations

import os
import subprocess
from typing import Sequence

# Demo scope: the kind cluster's application namespace.
ALLOWED_NAMESPACES = frozenset(
    ns.strip()
    for ns in os.getenv("TRIAGE_ALLOWED_NAMESPACES", "default").split(",")
    if ns.strip()
)

DEFAULT_NAMESPACE = os.getenv("TRIAGE_NAMESPACE", "default")
KUBECTL = os.getenv("KUBECTL_BIN", "kubectl")
KUBECTL_TIMEOUT_SEC = int(os.getenv("KUBECTL_TIMEOUT_SEC", "30"))


class ClusterError(RuntimeError):
    """Raised when a kubectl call fails or a namespace is blocked."""


def assert_namespace(namespace: str) -> str:
    ns = (namespace or DEFAULT_NAMESPACE).strip() or DEFAULT_NAMESPACE
    if ns not in ALLOWED_NAMESPACES:
        raise ClusterError(
            f"Namespace '{ns}' is not allowed. "
            f"Allowed: {', '.join(sorted(ALLOWED_NAMESPACES))}"
        )
    return ns


def run_kubectl(args: Sequence[str], *, check: bool = True) -> str:
    """Run kubectl and return stdout. Raises ClusterError on failure."""
    cmd = [KUBECTL, *args]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=KUBECTL_TIMEOUT_SEC,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ClusterError(
            f"kubectl not found ({KUBECTL}). Install kubectl or set KUBECTL_BIN."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ClusterError(f"kubectl timed out after {KUBECTL_TIMEOUT_SEC}s: {' '.join(cmd)}") from exc

    if check and completed.returncode != 0:
        err = (completed.stderr or completed.stdout or "").strip()
        raise ClusterError(err or f"kubectl failed ({completed.returncode}): {' '.join(cmd)}")
    out = (completed.stdout or "").strip()
    if completed.returncode != 0 and not out:
        out = (completed.stderr or "").strip()
    return out


def current_context() -> str:
    return run_kubectl(["config", "current-context"])


def cluster_snapshot(namespace: str | None = None) -> str:
    """
    Compact listing the planner sees before writing a plan.
    Shows pods (with status) and services in the allowed namespace.
    """
    ns = assert_namespace(namespace or DEFAULT_NAMESPACE)
    lines = [
        f"context: {current_context()}",
        f"namespace: {ns}",
        "",
        "PODS:",
    ]
    pods = run_kubectl(
        ["get", "pods", "-n", ns, "-o", "wide", "--no-headers"],
        check=False,
    )
    lines.append(pods if pods else "(no pods)")
    lines.append("")
    lines.append("SERVICES:")
    svcs = run_kubectl(
        ["get", "svc", "-n", ns, "-o", "wide", "--no-headers"],
        check=False,
    )
    lines.append(svcs if svcs else "(no services)")
    return "\n".join(lines)
