"""Kubernetes triage agent — plan-and-execute debugger for a real cluster."""

from .agent import build_agent, run_agent

__all__ = ["build_agent", "run_agent"]
