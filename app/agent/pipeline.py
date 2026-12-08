"""Google ADK pipeline orchestration and deterministic AI-trace cleanup callback."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.agent.subagents.applier import build_applier_agent
from app.agent.subagents.evaluator import build_evaluator_agent
from app.agent.subagents.scout import build_scout_agent
from app.agent.subagents.writer import build_writer_agent
from app.agent.tools.browser_apply import apply_with_browser_use
from app.agent.tools.db_tools import DbTools
from app.config import Settings
from app.services.database import Database
from app.services.profile_store import ProfileStore
from app.services.task_runner import TaskRunner
from app.services.text_cleaner import clean_ai_text

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


def _clean_nested_value(value: Any) -> Any:
    """Recursively sanitize strings inside dict/list tool arguments."""
    if isinstance(value, str):
        return clean_ai_text(value)
    if isinstance(value, list):
        return [_clean_nested_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _clean_nested_value(v) for k, v in value.items()}
    return value


def clean_agent_response_callback(callback_context: Any, llm_response: Any) -> Any:
    """ADK after_model_callback that cleans AI traces in every text part and tool call."""
    _ = callback_context
    content = getattr(llm_response, "content", None)
    parts = getattr(content, "parts", None) if content is not None else None
    if not parts:
        return llm_response

    for part in parts:
        text = getattr(part, "text", None)
        if isinstance(text, str) and text:
            part.text = clean_ai_text(text)
        function_call = getattr(part, "function_call", None)
        if function_call is not None:
            args = getattr(function_call, "args", None)
            if isinstance(args, dict):
                function_call.args = _clean_nested_value(args)
    return llm_response


def build_discovery_sequential_agent(settings: Settings, db: Database) -> Any:
    """Assemble the Google ADK SequentialAgent (Scout -> Evaluator -> Writer)."""
    from google.adk.agents import SequentialAgent

    ui_settings = db.get_settings()
    db_tools = DbTools(db)

    scout = build_scout_agent(
        model_name=ui_settings["scout_model"],
        prompts_dir=PROMPTS_DIR,
        db_tools=db_tools,
        after_model_callback=clean_agent_response_callback,
    )
    evaluator = build_evaluator_agent(
        model_name=ui_settings["evaluator_model"],
        prompts_dir=PROMPTS_DIR,
        db_tools=db_tools,
        after_model_callback=clean_agent_response_callback,
    )
    writer = build_writer_agent(
        model_name=ui_settings["writer_model"],
        prompts_dir=PROMPTS_DIR,
        db_tools=db_tools,
        after_model_callback=clean_agent_response_callback,
    )
    return SequentialAgent(
        name="JobDiscoveryPipeline",
        sub_agents=[scout, evaluator, writer],
    )


async def run_discovery_pipeline(
    settings: Settings,
    db: Database,
    profile_store: ProfileStore,
    runner: TaskRunner,
) -> None:
    """Execute the discovery, evaluation, and cover-letter drafting pipeline."""
    run_id = db.create_run("discover")
    try:
        api_key = settings.google_api_key or os.getenv("GOOGLE_API_KEY", "")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is missing. Configure it in .env before running agents.")

        os.environ.setdefault("GOOGLE_API_KEY", api_key)
        profile = profile_store.load_profile()
        sources = db.list_sources(enabled_only=True)
        ui_settings = db.get_settings()

        await runner.publish(
            "progress",
            f"Loaded profile and {len(sources)} enabled source(s). Initializing ADK pipeline...",
        )

        from google.adk.runners import InMemoryRunner
        from google.genai import types

        pipeline_agent = build_discovery_sequential_agent(settings, db)
        adk_runner = InMemoryRunner(agent=pipeline_agent, app_name="AutomJobSearcher")
        session = await adk_runner.session_service.create_session(
            app_name="AutomJobSearcher",
            user_id="local_user",
        )

        prompt_payload = {
            "profile": profile,
            "available_cvs": profile_store.list_cvs(),
            "enabled_sources": sources,
            "search_queries": ui_settings.get("search_queries", []),
        }
        user_msg = types.Content(
            role="user",
            parts=[
                types.Part.from_text(
                    text=(
                        "Run job discovery, fit evaluation, and plain-text cover-letter drafting "
                        "using this user context:\n"
                        + json.dumps(prompt_payload, ensure_ascii=False)
                    )
                )
            ],
        )

        events_count = 0
        async for event in adk_runner.run_async(
            user_id="local_user",
            session_id=session.id,
            new_message=user_msg,
        ):
            events_count += 1
            author = getattr(event, "author", "agent")
            await runner.publish("progress", f"{author} processed step #{events_count}")

        db.finish_run(run_id, "completed", f"Discovery finished ({events_count} agent events).")
    except Exception as exc:  # noqa: BLE001
        db.finish_run(run_id, "failed", str(exc))
        raise


async def run_apply_pipeline(
    settings: Settings,
    db: Database,
    profile_store: ProfileStore,
    runner: TaskRunner,
    job_ids: list[int] | None = None,
) -> None:
    """Run local browser-use form filling for approved or selected jobs."""
    run_id = db.create_run("apply")
    try:
        profile = profile_store.load_profile()
        available_cvs = profile_store.list_cvs()
        if not available_cvs:
            raise RuntimeError("No CV PDF uploaded. Upload a CV in Profile & CV before applying.")

        ui_settings = db.get_settings()
        auto_submit = bool(ui_settings.get("auto_submit", False))
        model_name = ui_settings.get("applier_model", "gemini-3.5-flash-lite")
        api_key = settings.google_api_key or os.getenv("GOOGLE_API_KEY", "")

        if job_ids:
            targets = [job for jid in job_ids if (job := db.get_job(jid)) is not None]
        else:
            targets = db.list_jobs(status="approved")

        if not targets:
            await runner.publish("progress", "No approved jobs queued for browser application.")
            db.finish_run(run_id, "completed", "0 jobs queued.")
            return

        processed = 0
        for job in targets:
            cv_path = profile_store.get_cv_path(job.get("selected_cv_filename"))
            if not cv_path:
                raise RuntimeError("No CV PDF uploaded. Upload a CV in Profile & CV before applying.")
            await runner.publish(
                "progress",
                f"Opening browser-use for #{job['id']}: {job['title']} ({job['company']}) [CV: {cv_path.name}]",
            )
            result = await apply_with_browser_use(
                job=job,
                cv_path=cv_path,
                profile=profile,
                browser_profile_dir=settings.browser_profile_dir,
                templates_dir=settings.templates_dir,
                model_name=model_name,
                api_key=api_key,
                auto_submit=auto_submit,
            )
            db.update_job(
                job["id"],
                {
                    "status": result["status"],
                    "notes": f"[{result['reason']}] {result['details']}".strip(),
                },
            )
            processed += 1
            await runner.publish(
                "progress",
                f"Job #{job['id']} -> {result['status']} ({result['reason']})",
            )

        db.finish_run(run_id, "completed", f"Processed {processed} application(s).")
    except Exception as exc:  # noqa: BLE001
        db.finish_run(run_id, "failed", str(exc))
        raise
