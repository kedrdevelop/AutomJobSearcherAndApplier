"""ScoutAgent factory for job discovery."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.tools import google_search
from google.genai import types

from app.agent.tools.db_tools import DbTools
from app.agent.tools.scraper import fetch_vacancy_text


def build_scout_agent(
    model_name: str,
    prompts_dir: Path,
    db_tools: DbTools,
    after_model_callback: Any = None,
) -> LlmAgent:
    """Create the ScoutAgent configured with SQLite source tools and Google Search."""
    instruction = (prompts_dir / "scout.md").read_text(encoding="utf-8")
    return LlmAgent(
        name="ScoutAgent",
        model=model_name,
        description="Discovers new job postings from web search and SQLite career sources.",
        instruction=instruction,
        tools=[
            google_search,
            fetch_vacancy_text,
            db_tools.list_enabled_sources,
            db_tools.add_discovered_source,
            db_tools.save_new_job,
        ],
        generate_content_config=types.GenerateContentConfig(
            tool_config=types.ToolConfig(include_server_side_tool_invocations=True),
        ),
        after_model_callback=after_model_callback,
    )
