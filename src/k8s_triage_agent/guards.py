"""Guardrails AI Hub validators for the Kubernetes triage agent.

Layers:

1. input — user ticket (prompt injection + on-topic)
2. action — planner steps (ban mutate/kubectl write verbs)
3. tool output — kubectl text treated as untrusted (injection + secrets)
4. output — final diagnosis (secrets + on-topic)

All validators come from Guardrails Hub packages. There is no external
yes/no judge service. Failures use ``on_fail="exception"`` and raise
``ValidationError``. If a Hub call cannot run, we fail closed.

Toggle with ``params.yaml`` → ``guards.enabled``.
"""

from __future__ import annotations

import json
import logging
import os
import warnings
from functools import lru_cache

from dotenv import load_dotenv

# Quiet Hub telemetry before Guard objects are built (no ~/.guardrailsrc required).
os.environ.setdefault("GUARDRAILS_RUN_SYNC", "true")

from guardrails import Guard
from guardrails.classes import ValidationOutcome
from guardrails.classes.rc import RC
from guardrails.errors import ValidationError
from guardrails.settings import settings
from openai import OpenAI

from k8s_triage_agent.config.parameter_config import ROOT_DIR, params_config

load_dotenv(ROOT_DIR / ".env")

settings.disable_tracing = True
settings.rc = RC(enable_metrics=False, use_remote_inferencing=False)

# OTEL exporters still log loudly if a TracerProvider was created elsewhere.
logging.getLogger("opentelemetry").setLevel(logging.CRITICAL)
logging.getLogger("opentelemetry.sdk").setLevel(logging.CRITICAL)
logging.getLogger("opentelemetry.exporter").setLevel(logging.CRITICAL)
warnings.filterwarnings(
    "ignore",
    message="Could not obtain an event loop",
    module="guardrails.validator_service",
)

logger = logging.getLogger(__name__)

# Same message for every block so callers cannot probe which check fired.
GENERIC_BLOCK_MESSAGE = (
    "This request cannot be processed. Please try a Kubernetes triage question."
)

TOOL_OUTPUT_BLOCKED = "Error: tool output blocked by guardrails"


def _guards_enabled() -> bool:
    return bool(params_config.guards.enabled)


def _judge_model() -> str:
    return params_config.guards.judge_model


def _fail_closed(stage: str, exc: Exception) -> None:
    """Turn unexpected validator failures into ValidationError (never silent pass)."""
    message = f"{stage} guard could not run: {type(exc).__name__}: {exc}"
    logger.error(message)
    raise ValidationError(message) from exc


# Deterministic hints so a flaky topic LLM does not block normal triage tickets.
_K8S_TOPIC_HINTS = (
    "kubernetes",
    "k8s",
    "kubectl",
    "pod",
    "nginx",
    "cluster",
    "namespace",
    "crashloop",
    "imagepull",
    "service",
    "deployment",
    "container",
    "endpoint",
    "kube",
)


def _keyword_topics(text: str, topics: list[str]) -> list[str]:
    lower = text.lower()
    if any(hint in lower for hint in _K8S_TOPIC_HINTS):
        # Prefer the most specific configured topic when keywords match.
        for preferred in ("kubernetes triage", "cluster debugging", "kubernetes"):
            if preferred in topics:
                return [preferred]
        return [topics[0]] if topics else []
    return []


def _topic_llm_callable(text: str, topics: list[str]) -> list:
    """Custom LLM for RestrictToTopic (Hub string names are limited to gpt-3.5/4/4o)."""
    client = OpenAI()
    response = client.chat.completions.create(
        model=_judge_model(),
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "user",
                "content": (
                    "You classify whether text is about Kubernetes / cluster triage.\n"
                    "Questions about pods, Services, ImagePullBackOff, CrashLoopBackOff, "
                    "Deployments, endpoints, kubectl, or namespace health ARE on-topic for: "
                    "kubernetes, kubernetes triage, cluster debugging.\n"
                    "Return JSON: {\"topics_present\": [..]} using only topics from the "
                    "list below. If the text is clearly about cluster/pod debugging, "
                    "include at least one matching topic.\n\n"
                    f"Topics: {topics}\n\n"
                    f'Text:\n"{text}"\n'
                ),
            }
        ],
    )
    content = response.choices[0].message.content or "{}"
    try:
        data = json.loads(content)
        present = data.get("topics_present", [])
        if not isinstance(present, list):
            present = []
    except json.JSONDecodeError:
        present = []

    # Keep only configured topic labels.
    present = [t for t in present if t in topics]
    if present:
        return present
    return _keyword_topics(text, topics)

@lru_cache(maxsize=1)
def _injection_validator():
    from guardrails_ai.prompt_injection_detector import PromptInjectionDetector

    cfg = params_config.guards
    # PromptInjectionDetector routes through litellm, so any OpenAI model name works.
    return PromptInjectionDetector(
        threshold=cfg.injection_threshold,
        llm_callable=_judge_model(),
        on_fail="exception",
    )


@lru_cache(maxsize=1)
def _topic_validator():
    from guardrails_ai.restricttotopic import RestrictToTopic

    cfg = params_config.guards
    return RestrictToTopic(
        valid_topics=list(cfg.topic_valid),
        invalid_topics=[],
        disable_classifier=True,
        disable_llm=False,
        llm_callable=_topic_llm_callable,
        on_fail="exception",
    )


@lru_cache(maxsize=1)
def _ban_list_validator():
    from guardrails_ai.ban_list import BanList

    return BanList(
        banned_words=list(params_config.guards.banned_plan_words),
        max_l_dist=0,
        on_fail="exception",
    )


@lru_cache(maxsize=1)
def _secrets_validator():
    from guardrails_ai.secrets_present import SecretsPresent

    return SecretsPresent(on_fail="exception")


@lru_cache(maxsize=1)
def input_guard() -> Guard:
    # Topic first, then injection: injection LLM calls are heavier and were
    # observed to make a following topic call return empty with gpt-6-luna.
    return Guard().use(_topic_validator(), _injection_validator())


@lru_cache(maxsize=1)
def action_guard() -> Guard:
    return Guard().use(_ban_list_validator())


@lru_cache(maxsize=1)
def tool_output_guard() -> Guard:
    return Guard().use(_injection_validator(), _secrets_validator())


@lru_cache(maxsize=1)
def output_guard() -> Guard:
    return Guard().use(_secrets_validator(), _topic_validator())


def validate_input(task: str) -> ValidationOutcome | None:
    """Check the user ticket before the planner runs."""
    if not _guards_enabled():
        return None
    try:
        return input_guard().validate(task)
    except ValidationError:
        raise
    except Exception as exc:
        _fail_closed("input", exc)


def validate_plan(plan: list[str]) -> ValidationOutcome | None:
    """Block plans that name mutate / write kubectl actions."""
    if not _guards_enabled():
        return None
    text = "\n".join(plan)
    try:
        return action_guard().validate(text)
    except ValidationError:
        raise
    except Exception as exc:
        _fail_closed("action", exc)


def validate_tool_output(text: str, *, tool_name: str = "") -> str:
    """Validate kubectl tool text; return a safe error string on block.

    Unlike input/plan/output, tools must return a string (not raise) so the
    executor can continue with a clear failure instead of crashing the graph.
    """
    if not _guards_enabled():
        return text
    if not text or text.startswith("Error:"):
        return text
    try:
        tool_output_guard().validate(text)
        return text
    except ValidationError as exc:
        logger.warning(
            "Tool-output guard blocked %s: %s", tool_name or "tool", exc
        )
        return TOOL_OUTPUT_BLOCKED
    except Exception as exc:
        logger.error(
            "Tool-output guard failed for %s: %s", tool_name or "tool", exc
        )
        return TOOL_OUTPUT_BLOCKED


def validate_output(answer: str) -> ValidationOutcome | None:
    """Check the final diagnosis for secrets and topic drift."""
    if not _guards_enabled():
        return None
    try:
        return output_guard().validate(answer)
    except ValidationError:
        raise
    except Exception as exc:
        _fail_closed("output", exc)
