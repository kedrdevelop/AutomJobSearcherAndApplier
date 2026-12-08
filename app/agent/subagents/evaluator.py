"""EvaluatorAgent factory and Pydantic output schema."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent
from pydantic import BaseModel, Field

from app.agent.tools.db_tools import DbTools
from app.agent.tools.scraper import fetch_vacancy_text


class JobEvaluation(BaseModel):
    """Structured job fit evaluation produced by EvaluatorAgent."""

    fit_score: int = Field(ge=0, le=100, description="Suitability score from 0 to 100")
    language: str = Field(default="en", description="Two-letter ISO language code")
    dealbreakers: list[str] = Field(default_factory=list, description="Hard mismatches or blockers")
    angles: list[str] = Field(
        default_factory=list,
        description="Concrete profile projects or highlights matching the vacancy",
    )


def build_evaluator_agent(
    model_name: str,
    prompts_dir: Path,
    db_tools: DbTools,
    after_model_callback: Any = None,
) -> LlmAgent:
    """Create the EvaluatorAgent configured with structured Pydantic output."""
    instruction = (prompts_dir / "evaluator.md").read_text(encoding="utf-8")
    return LlmAgent(
        name="EvaluatorAgent",
        model=model_name,
        description="Evaluates fetched job descriptions against profile.yaml.",
        instruction=instruction,
        output_schema=JobEvaluation,
        tools=[fetch_vacancy_text, db_tools.update_job_status],
        after_model_callback=after_model_callback,
    )
