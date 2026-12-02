"""Streamlit UI for the LangSmith prompt-hub triage agent.

Uses ``agents_langsmith.build_agent`` (prompts from LangSmith Prompt Hub) instead
of the hardcoded prompts in ``agent.py``.

Local (Kind):

    ./kind/scripts/setup.sh
    streamlit run frontend/app_langsmith.py

Requires ``LANGSMITH_API_KEY`` (and pushed Hub prompts). Optional:
``LANGSMITH_PROMPT_TAG`` to pin a commit tag.
"""

from __future__ import annotations

import os

import streamlit as st

from k8s_triage_agent.agents_langsmith import build_agent, run_agent
from k8s_triage_agent.cluster import (
    DEFAULT_NAMESPACE,
    cluster_snapshot,
    current_context,
)
from k8s_triage_agent.prompts import (
    EXECUTOR_PROMPT_NAME,
    PLANNER_PROMPT_NAME,
    PROMPT_TAG,
    RESPONDER_PROMPT_NAME,
    clear_prompt_cache,
    load_system_prompt,
    prompt_identifier,
)
from k8s_triage_agent.tools import TOOL_LIST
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
    page_title="Kubernetes Triage Agent (LangSmith prompts)",
    page_icon="🩺",
    layout="wide",
)

st.title("Kubernetes Triage Agent")
st.caption(
    "LangSmith Prompt Hub variant — same graph as the hardcoded UI, but system "
    "prompts are pulled from LangSmith (with local fallback)."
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
            "Broken demo workloads:\n\n"
            "```bash\n./scripts/apply-broken-lab.sh\n```"
        )

    st.header("LangSmith prompts")
    st.caption(
        "Pulling: "
        f"`{prompt_identifier(PLANNER_PROMPT_NAME)}`, "
        f"`{prompt_identifier(EXECUTOR_PROMPT_NAME)}`, "
        f"`{prompt_identifier(RESPONDER_PROMPT_NAME)}`"
        + (f" (tag `{PROMPT_TAG}`)" if PROMPT_TAG else " (latest commit)")
    )
    if not os.getenv("LANGSMITH_API_KEY"):
        st.warning(
            "LANGSMITH_API_KEY is not set — pulls fall back to local default text."
        )

    fetch_latest_each_run = st.checkbox(
        "Fetch latest prompts on every Run triage",
        value=True,
        help=(
            "Passes refresh_prompts=True into build_agent(), which clears the "
            "in-process LangSmith pull cache. Uncheck to demo caching."
        ),
    )
    if st.button("Reload prompts from LangSmith", use_container_width=True):
        clear_prompt_cache()
        st.success("Prompt cache cleared. Next Run triage will pull from LangSmith.")

    if st.button("Show loaded planner prompt", use_container_width=True):
        # Always bypass cache so this button reflects Hub right now.
        clear_prompt_cache()
        try:
            text = load_system_prompt(
                PLANNER_PROMPT_NAME,
                default_namespace=DEFAULT_NAMESPACE,
                tool_list=TOOL_LIST,
            )
            st.session_state.loaded_planner_prompt = text
        except Exception as exc:
            st.session_state.loaded_planner_prompt = f"Error loading prompt: {exc}"

    if st.session_state.get("loaded_planner_prompt"):
        with st.expander("Loaded planner system prompt (from LangSmith pull)", expanded=True):
            preview = st.session_state.loaded_planner_prompt
            if "at most 6 steps" in preview:
                st.success("Verified: contains **at most 6 steps**")
            elif "at most 8 steps" in preview:
                st.warning("Still seeing **at most 8 steps** — Hub/tag may not have updated.")
            else:
                st.info("Neither 'at most 6' nor 'at most 8' found — check the text below.")
            st.code(preview, language="markdown")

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
    help="Ask about a pod or service in the lab namespace.",
)
st.session_state.question = question

col_run, col_clear = st.columns([1, 1])
with col_run:
    run_clicked = st.button(
        "Run triage", type="primary", use_container_width=True, disabled=not ready
    )
with col_clear:
    if st.button("Clear last result", use_container_width=True):
        st.session_state.pop("last_state", None)

if run_clicked:
    task = question.strip()
    if not task:
        st.warning("Enter a question first.")
    else:
        with st.spinner("Planner → executor loop → responder (LangSmith prompts)…"):
            try:
                agent = build_agent(refresh_prompts=fetch_latest_each_run)
                st.session_state.last_state = run_agent(agent, task, full=True)
            except Exception as exc:
                st.session_state.last_state = None
                st.error(f"Agent run failed: {exc}")

if "snapshot" in st.session_state:
    with st.expander("Cluster snapshot (what the planner sees)", expanded=False):
        st.code(st.session_state.snapshot, language="text")

state = st.session_state.get("last_state")
if not state:
    st.info(
        "Ask a question and click **Run triage** to see the plan, step results, "
        "and diagnosis."
    )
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
