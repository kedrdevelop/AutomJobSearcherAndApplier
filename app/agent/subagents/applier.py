"""ApplierAgent factory wrapping local browser-use form filling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent

from app.agent.tools.db_tools import DbTools


def build_applier_agent(
    model_name: str,
    prompts_dir: Path,
    db_tools: DbTools,
    apply_tool: Any,
    after_model_callback: Any = None,
) -> LlmAgent:
    """Create the ApplierAgent that delegates DOM form filling to browser-use."""
    instruction = (prompts_dir / "applier.md").read_text(encoding="utf-8")
    return LlmAgent(
        name="ApplierAgent",
        model=model_name,
        description="Submits or prepares approved job applications via local browser-use.",
        instruction=instruction,
        tools=[apply_tool, db_tools.update_job_status],
        after_model_callback=after_model_callback,
    )
