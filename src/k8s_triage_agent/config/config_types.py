"""Pydantic models for params.yaml."""

from __future__ import annotations

from pydantic import BaseModel, Field


class AgentConfig(BaseModel):
    planner_model: str
    worker_model: str
    recursion_limit: int = Field(gt=0)

    model_config = {"extra": "forbid"}


class PromptsConfig(BaseModel):
    tag: str | None = None
    planner_prompt_name: str
    executor_prompt_name: str
    responder_prompt_name: str

    model_config = {"extra": "forbid"}


class EvalsConfig(BaseModel):
    judge_model: str
    threshold: float = Field(ge=0.0, le=1.0)

    model_config = {"extra": "forbid"}


class GuardsConfig(BaseModel):
    enabled: bool = True
    judge_model: str = "gpt-6-luna"
    injection_threshold: float = Field(default=0.8, ge=0.0, le=1.0)
    topic_valid: list[str] = Field(min_length=1)
    banned_plan_words: list[str] = Field(min_length=1)

    model_config = {"extra": "forbid"}


class Params(BaseModel):
    agent: AgentConfig
    prompts: PromptsConfig
    evals: EvalsConfig
    guards: GuardsConfig

    model_config = {"extra": "forbid"}
