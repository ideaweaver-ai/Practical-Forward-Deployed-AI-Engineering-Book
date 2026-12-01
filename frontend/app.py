"""Streamlit UI for the Kubernetes triage agent.

Local (Kind):

    ./kind/scripts/setup.sh
    streamlit run frontend/app.py

EKS: deploy via CD, then apply the same broken workloads onto the cluster:

    ./scripts/apply-broken-lab.sh
"""

from __future__ import annotations

import streamlit as st

from k8s_triage_agent.agent import build_agent, run_agent
from k8s_triage_agent.cluster import (
    DEFAULT_NAMESPACE,
    cluster_snapshot,
    current_context,
)
from k8s_triage_agent.tracing import configure_langsmith_tracing, tracing_status_line

configure_langsmith_tracing()

EXAMPLE_QUESTIONS = [
    "Why is my-nginx not running?",
    "Why is crashloop-test failing?",
    "Why does broken-service have no endpoints?",
    "What is unhealthy in the default namespace?",
]


def _cluster_ready() -> tuple[bool, str]:
    try:
        ctx = current_context()
        return True, ctx
    except Exception as exc:
        return False, str(exc)


def _preview(text: object, limit: int = 400) -> str:
    cleaned = str(text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit] + "…"


st.set_page_config(
    page_title="Kubernetes Triage Agent",
    page_icon="🩺",
    layout="wide",
)

st.title("Kubernetes Triage Agent")
st.caption(
    "Plan-and-execute LangGraph agent that diagnoses real cluster failures "
    "(Kind locally, or EKS in the cloud) with read-only kubectl tools."
)

ready, context_or_error = _cluster_ready()

with st.sidebar:
    st.header("Cluster")
    if ready:
        st.success(f"context: `{context_or_error}`")
        st.info(f"namespace: `{DEFAULT_NAMESPACE}`")
    else:
        st.error("Cannot reach kubectl / cluster")
        st.code(context_or_error)
        st.markdown(
            "Local Kind lab:\n\n"
            "```bash\n./kind/scripts/setup.sh\n./kind/scripts/verify.sh\n```\n\n"
            "EKS: the pod uses its ServiceAccount (in-cluster). "
            "If this still fails after CD, check RBAC on `k8s-triage-agent`.\n\n"
            "Broken demo workloads on the current kubectl context:\n\n"
            "```bash\n./scripts/apply-broken-lab.sh\n```"
        )

    st.header("Observability")
    st.caption(tracing_status_line())

    st.header("Examples")
    for example in EXAMPLE_QUESTIONS:
        if st.button(example, use_container_width=True):
            st.session_state.question = example

    if st.button("Refresh cluster snapshot", use_container_width=True, disabled=not ready):
        try:
            st.session_state.snapshot = cluster_snapshot(DEFAULT_NAMESPACE)
        except Exception as exc:
            st.session_state.snapshot = f"Error: {exc}"

question = st.text_area(
    "Ask a triage question",
    value=st.session_state.get("question", EXAMPLE_QUESTIONS[0]),
    height=100,
    help="Ask about a pod or service in the lab namespace, the same way you would ask a teammate.",
)
st.session_state.question = question

col_run, col_clear = st.columns([1, 1])
with col_run:
    run_clicked = st.button("Run triage", type="primary", use_container_width=True, disabled=not ready)
with col_clear:
    if st.button("Clear last result", use_container_width=True):
        st.session_state.pop("last_state", None)

if run_clicked:
    task = question.strip()
    if not task:
        st.warning("Enter a question first.")
    else:
        with st.spinner("Planner → executor loop → responder…"):
            try:
                agent = build_agent()
                st.session_state.last_state = run_agent(agent, task, full=True)
            except Exception as exc:
                st.session_state.last_state = None
                st.error(f"Agent run failed: {exc}")

if "snapshot" in st.session_state:
    with st.expander("Cluster snapshot (what the planner sees)", expanded=False):
        st.code(st.session_state.snapshot, language="text")

state = st.session_state.get("last_state")
if not state:
    st.info("Ask a question and click **Run triage** to see the plan, step results, and diagnosis.")
    st.stop()

st.subheader("Plan")
plan = state.get("plan") or []
if not plan:
    st.write("_No steps returned._")
else:
    for i, step in enumerate(plan, start=1):
        st.markdown(f"{i}. {step}")

st.subheader("Step results")
past_steps = state.get("past_steps") or []
if not past_steps:
    st.write("_No step results yet._")
else:
    for i, (step, result) in enumerate(past_steps, start=1):
        with st.expander(f"Step {i}: {step}", expanded=(i == len(past_steps))):
            st.write(_preview(result, limit=2000))

st.subheader("Diagnosis")
st.markdown(str(state.get("response", "") or ""))
