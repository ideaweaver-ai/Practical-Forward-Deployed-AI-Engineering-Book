"""
Cluster helpers for the Kubernetes triage agent.

Uses the current kubectl context when one exists (Kind on a laptop, or a
local kubeconfig). Inside an EKS/Kubernetes pod with a ServiceAccount,
bootstraps a kubeconfig from the in-cluster token so the same kubectl
tools work without Kind.

Tools are namespace-scoped: only ALLOWED_NAMESPACES can be inspected.
"""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Sequence

# Demo scope: application namespaces the agent may inspect.
ALLOWED_NAMESPACES = frozenset(
    ns.strip()
    for ns in os.getenv("TRIAGE_ALLOWED_NAMESPACES", "default").split(",")
    if ns.strip()
)

DEFAULT_NAMESPACE = os.getenv("TRIAGE_NAMESPACE", "default")
KUBECTL = os.getenv("KUBECTL_BIN", "kubectl")
KUBECTL_TIMEOUT_SEC = int(os.getenv("KUBECTL_TIMEOUT_SEC", "30"))

_SA_TOKEN = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
_SA_CA = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
_IN_CLUSTER_CONTEXT = "in-cluster"
_kubeconfig_ready = False
_kubeconfig_lock = threading.Lock()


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


def ensure_kubectl_config() -> None:
    """Make kubectl usable in-cluster when no kubeconfig/context exists.

    Idempotent. No-op when a normal kubeconfig already has a current context
    (local Kind / laptop). When the process runs inside a pod, writes a
    minimal kubeconfig that uses the ServiceAccount token.
    """
    global _kubeconfig_ready
    if _kubeconfig_ready:
        return
    with _kubeconfig_lock:
        if _kubeconfig_ready:
            return
        if _has_current_context():
            _kubeconfig_ready = True
            return
        if not (_SA_TOKEN.is_file() and _SA_CA.is_file()):
            # Not in a pod and no context — leave errors to the next kubectl call.
            _kubeconfig_ready = True
            return
        _write_in_cluster_kubeconfig()
        _kubeconfig_ready = True


def _has_current_context() -> bool:
    try:
        completed = subprocess.run(
            [KUBECTL, "config", "current-context"],
            capture_output=True,
            text=True,
            timeout=KUBECTL_TIMEOUT_SEC,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0 and bool((completed.stdout or "").strip())


def _write_in_cluster_kubeconfig() -> None:
    """Point kubectl at https://kubernetes.default.svc with the pod SA."""
    kube_dir = Path.home() / ".kube"
    kube_dir.mkdir(parents=True, exist_ok=True)
    kubeconfig = kube_dir / "config"
    # Prefer writing only if missing, but always refresh when we got here
    # because current-context was unset.
    server = os.getenv("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
    port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
    # Prefer IPv4/IPv6 literal form when host is an IP (common in pods).
    if ":" in server and not server.startswith("["):
        api = f"https://[{server}]:{port}"
    else:
        api = f"https://{server}:{port}"

    token = _SA_TOKEN.read_text(encoding="utf-8").strip()
    # kubectl --embed-certs via file path is easiest and avoids shell escaping.
    ca_path = str(_SA_CA)

    def _run(args: list[str]) -> None:
        completed = subprocess.run(
            [KUBECTL, *args],
            capture_output=True,
            text=True,
            timeout=KUBECTL_TIMEOUT_SEC,
            check=False,
            env={**os.environ, "KUBECONFIG": str(kubeconfig)},
        )
        if completed.returncode != 0:
            err = (completed.stderr or completed.stdout or "").strip()
            raise ClusterError(
                f"failed to bootstrap in-cluster kubeconfig ({' '.join(args)}): {err}"
            )

    os.environ.setdefault("KUBECONFIG", str(kubeconfig))
    _run(
        [
            "config",
            "set-cluster",
            _IN_CLUSTER_CONTEXT,
            f"--server={api}",
            f"--certificate-authority={ca_path}",
            "--embed-certs=true",
        ]
    )
    _run(
        [
            "config",
            "set-credentials",
            _IN_CLUSTER_CONTEXT,
            f"--token={token}",
        ]
    )
    _run(
        [
            "config",
            "set-context",
            _IN_CLUSTER_CONTEXT,
            f"--cluster={_IN_CLUSTER_CONTEXT}",
            f"--user={_IN_CLUSTER_CONTEXT}",
        ]
    )
    _run(["config", "use-context", _IN_CLUSTER_CONTEXT])


def run_kubectl(args: Sequence[str], *, check: bool = True) -> str:
    """Run kubectl and return stdout. Raises ClusterError on failure."""
    ensure_kubectl_config()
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
    ensure_kubectl_config()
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
