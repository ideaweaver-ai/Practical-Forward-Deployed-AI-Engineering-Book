"""Upload the triage agent system prompts to LangSmith Prompt Hub.

Usage (from the repository root, venv active, LANGSMITH_API_KEY in .env):

    python -m k8s_triage_agent.push_prompts

Re-running when nothing changed prints "unchanged, skipped".
After the first push, prefer editing prompts in the LangSmith UI and tagging
commits (e.g. production). Use ``LANGSMITH_PROMPT_TAG`` to pin the app.
"""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.prompts import ChatPromptTemplate
from langsmith import Client

from k8s_triage_agent.prompts import (
    PROMPT_DEFAULTS,
    make_chat_prompt,
)

_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env")


def _system_template(prompt: ChatPromptTemplate) -> str | None:
    """Best-effort extract of the first system message template string."""
    try:
        for msg in prompt.messages:
            # MessagePromptTemplate / SystemMessagePromptTemplate
            role = getattr(msg, "role", None) or getattr(
                getattr(msg, "prompt", None), "role", None
            )
            template = getattr(getattr(msg, "prompt", None), "template", None)
            if template is None and hasattr(msg, "template"):
                template = msg.template
            # langchain ChatPromptTemplate stores SystemMessagePromptTemplate
            from langchain_core.prompts.chat import SystemMessagePromptTemplate

            if isinstance(msg, SystemMessagePromptTemplate):
                return msg.prompt.template
            if role == "system" and isinstance(template, str):
                return template
        # Fallback: format with empty optional vars may fail; stringify first message
        if prompt.messages:
            first = prompt.messages[0]
            inner = getattr(first, "prompt", None)
            if inner is not None and hasattr(inner, "template"):
                return inner.template
    except Exception:
        return None
    return None


def is_up_to_date(client: Client, name: str, desired_text: str) -> bool:
    """True if LangSmith's latest commit already has this system template."""
    try:
        existing = client.pull_prompt(name)
    except Exception:
        return False
    if not isinstance(existing, ChatPromptTemplate):
        return False
    current = _system_template(existing)
    return current == desired_text


def push_prompts() -> int:
    if not __import__("os").getenv("LANGSMITH_API_KEY"):
        print(
            "error: LANGSMITH_API_KEY is not set. Add it to .env "
            "(Settings → API Keys in smith.langchain.com).",
            file=sys.stderr,
        )
        return 1

    client = Client()
    for name, (text, description) in PROMPT_DEFAULTS.items():
        if is_up_to_date(client, name, text):
            print(f"{name}: unchanged, skipped")
            continue

        prompt = make_chat_prompt(text)
        url = client.push_prompt(
            name,
            object=prompt,
            description=description,
            tags=["k8s-triage", "plan-and-execute"],
        )
        print(f"{name}: pushed → {url}")

    print("Done. Open Prompts in LangSmith to review, commit tags, and edit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(push_prompts())
