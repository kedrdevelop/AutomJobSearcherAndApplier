"""Google ADK and local browser-use pipeline orchestration (decoupled 3-stage flow)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from app.agent.subagents.evaluator import build_evaluator_agent
from app.agent.subagents.scout import build_scout_agent
from app.agent.subagents.writer import build_writer_agent
from app.agent.tools.browser_apply import apply_with_browser_use
from app.agent.tools.browser_search import search_jobs_with_browser
from app.agent.tools.db_tools import DbTools
from app.agent.tools.scraper import fetch_vacancy_text
from app.config import Settings
from app.services.database import Database
from app.services.profile_store import ProfileStore
from app.services.task_runner import TaskRunner
from app.services.text_cleaner import clean_ai_text, clean_ai_url

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


def _clean_nested_value(value: Any, key: str | None = None) -> Any:
    """Recursively sanitize strings inside dict/list tool arguments while preserving URLs."""
    if isinstance(value, str):
        if key and (key == "url" or key.endswith("_url")):
            return clean_ai_url(value)
        return clean_ai_text(value)
    if isinstance(value, list):
        return [_clean_nested_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _clean_nested_value(v, key=k) for k, v in value.items()}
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


async def _run_adk_agent(
    agent: Any,
    app_name: str,
    prompt_text: str,
    runner: TaskRunner,
) -> int:
    """Run a single ADK agent and stream formatted tool-call progress events."""
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    adk_runner = InMemoryRunner(agent=agent, app_name=app_name)
    session = await adk_runner.session_service.create_session(
        app_name=app_name,
        user_id="local_user",
    )
    user_msg = types.Content(
        role="user",
        parts=[types.Part.from_text(text=prompt_text)],
    )

    events_count = 0
    async for event in adk_runner.run_async(
        user_id="local_user",
        session_id=session.id,
        new_message=user_msg,
    ):
        events_count += 1
        author = getattr(event, "author", "agent")
        content = getattr(event, "content", None)
        parts = getattr(content, "parts", None) if content is not None else None
        tool_labels: list[str] = []
        if parts:
            for part in parts:
                fc = getattr(part, "function_call", None)
                if fc is not None and getattr(fc, "name", None):
                    args = getattr(fc, "args", {}) or {}
                    preview = args.get("title") or args.get("url") or args.get("job_id") or ""
                    tool_labels.append(f"{fc.name}({preview})" if preview else fc.name)
        detail = f" -> {', '.join(tool_labels)}" if tool_labels else ""
        await runner.publish("progress", f"{author} step #{events_count}{detail}")
    return events_count


async def run_discovery_pipeline(
    settings: Settings,
    db: Database,
    profile_store: ProfileStore,
    runner: TaskRunner,
    search_mode: str = "auto",
    max_jobs: int = 5,
) -> None:
    """Stage 1: Real browser search (browser-use) + EvaluatorAgent validation (no WriterAgent)."""
    run_id = db.create_run("discover")
    try:
        api_key = settings.google_api_key or os.getenv("GOOGLE_API_KEY", "")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is missing. Configure it in .env before running agents.")

        os.environ.setdefault("GOOGLE_API_KEY", api_key)
        profile = profile_store.load_profile()
        available_cvs = profile_store.list_cvs()
        ui_settings = db.get_settings()
        browser_mode = str(ui_settings.get("browser_mode", "chromium"))
        search_method = str(ui_settings.get("search_method", "browser_ai"))
        ai_mode_model = str(ui_settings.get("ai_mode_model", "4 Neon"))
        search_priorities = ui_settings.get("search_priorities") or {}

        if search_method == "model_search":
            await runner.publish(
                "progress",
                f"Stage 1 (Search & Validate): running ADK Model Deep Search (mode={search_mode}, max_jobs={max_jobs})...",
            )
            db_tools = DbTools(db)
            scout = build_scout_agent(
                model_name=ui_settings["scout_model"],
                prompts_dir=PROMPTS_DIR,
                db_tools=db_tools,
                after_model_callback=clean_agent_response_callback,
            )
            scout_payload = {
                "search_mode": search_mode,
                "max_jobs": max_jobs,
                "search_priorities": search_priorities,
                "targeting": profile.get("targeting", {}),
                "search_queries": ui_settings.get("search_queries", []),
                "enabled_sources": db.list_sources(enabled_only=True),
            }
            await _run_adk_agent(
                agent=scout,
                app_name="AutomJobSearcher",
                prompt_text=(
                    f"Run Deep Research job discovery (mode={search_mode}, max_jobs={max_jobs}). "
                    "Prefer direct company career pages and niche ATS boards; verify EVERY URL with `fetch_vacancy_text(url)` "
                    "before calling `save_new_job(...)` and preserve exact '--' hyphens in URLs.\n"
                    + json.dumps(scout_payload, ensure_ascii=False)
                ),
                runner=runner,
            )
            saved_jobs = db.list_jobs(status="new")
            ingested_from_ai_mode = False
        else:
            await runner.publish(
                "progress",
                f"Stage 1 (Search & Validate): launching {browser_mode} ({search_method}, model={ai_mode_model}, mode={search_mode}, max_jobs={max_jobs})...",
            )
            main_loop = asyncio.get_running_loop()

            def _threadsafe_status(msg: str) -> None:
                asyncio.run_coroutine_threadsafe(
                    runner.publish("progress", msg),
                    main_loop,
                )

            search_res = await search_jobs_with_browser(
                db=db,
                profile=profile,
                available_cvs=available_cvs,
                browser_profile_dir=settings.browser_profile_dir,
                search_mode=search_mode,
                search_method=search_method,
                ai_mode_model=ai_mode_model,
                max_jobs=max_jobs,
                search_queries=ui_settings.get("search_queries", []),
                search_priorities=search_priorities,
                model_name=ui_settings.get("scout_model", "gemini-3.5-flash-lite"),
                api_key=api_key,
                browser_mode=browser_mode,
                on_status=_threadsafe_status,
            )
            saved_jobs = search_res.get("saved_jobs", [])
            ingested_from_ai_mode = bool(search_res.get("ingested_from_ai_mode"))
            await runner.publish(
                "progress",
                f"Browser search finished: saved {len(saved_jobs)} job(s).",
            )

        # Verify live HTTP availability for newly ingested AI Mode jobs (zero LLM tokens)
        if ingested_from_ai_mode and saved_jobs:
            await runner.publish("progress", f"Verifying {len(saved_jobs)} URL(s) via HTTP check...")
            for saved in saved_jobs:
                job = db.get_job(saved["job_id"])
                if not job or job.get("status") == "needs_manual" or "/#" in str(job.get("url") or ""):
                    continue
                fetched = await fetch_vacancy_text(job["url"])
                err = str(fetched.get("error") or "")
                if any(code in err for code in ("404", "410")):
                    db.update_job(
                        job["id"],
                        {
                            "status": "skipped",
                            "fit_reason": f"Link unreachable ({err})",
                        },
                    )
                elif fetched.get("text") and not job.get("description"):
                    db.update_job(job["id"], {"description": fetched["text"][:12000]})

        new_jobs = db.list_jobs(status="new")
        if new_jobs:
            await runner.publish(
                "progress",
                f"Validating & ranking {len(new_jobs)} unrated job(s) with EvaluatorAgent...",
            )
            db_tools = DbTools(db)
            evaluator = build_evaluator_agent(
                model_name=ui_settings["evaluator_model"],
                prompts_dir=PROMPTS_DIR,
                db_tools=db_tools,
                after_model_callback=clean_agent_response_callback,
            )
            eval_payload = {
                "profile": profile,
                "available_cvs": available_cvs,
                "search_priorities": search_priorities,
                "jobs_to_evaluate": new_jobs,
            }
            await _run_adk_agent(
                agent=evaluator,
                app_name="AutomJobSearcher",
                prompt_text=(
                    "Evaluate every job in `jobs_to_evaluate` (call `fetch_vacancy_text(url)` if description is incomplete), "
                    "apply `search_priorities` weights (freshness first!), write a clear `fit_reason` in words, "
                    "verify it is open and matches `employment_type`, select the best CV from `available_cvs`, "
                    "detect language, set `needs_cover_letter`, and persist each result with `update_job_evaluation(...)`.\n"
                    + json.dumps(eval_payload, ensure_ascii=False)
                ),
                runner=runner,
            )

        counts = db.get_status_counts()
        db.finish_run(
            run_id,
            "completed",
            (
                f"Search & Validate finished: {len(saved_jobs)} found, "
                f"{counts.get('evaluated', 0)} evaluated, {counts.get('total', 0)} total in DB."
            ),
        )
    except Exception as exc:  # noqa: BLE001
        db.finish_run(run_id, "failed", str(exc))
        raise


async def run_write_cl_pipeline(
    settings: Settings,
    db: Database,
    profile_store: ProfileStore,
    runner: TaskRunner,
    job_ids: list[int] | None = None,
) -> None:
    """Stage 2: Run WriterAgent ONLY for evaluated/selected jobs that need a Cover Letter."""
    run_id = db.create_run("write_cl")
    try:
        api_key = settings.google_api_key or os.getenv("GOOGLE_API_KEY", "")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is missing. Configure it in .env before running agents.")

        os.environ.setdefault("GOOGLE_API_KEY", api_key)
        profile = profile_store.load_profile()
        ui_settings = db.get_settings()

        if job_ids:
            candidates = [job for jid in job_ids if (job := db.get_job(jid)) is not None]
        else:
            candidates = [
                job for job in db.list_jobs(status="evaluated") if job.get("needs_cover_letter", True)
            ]

        if not candidates:
            await runner.publish("progress", "No evaluated jobs requiring a Cover Letter.")
            db.finish_run(run_id, "completed", "0 CL drafts needed.")
            return

        await runner.publish(
            "progress",
            f"Stage 2 (Write CL): drafting Cover Letters for {len(candidates)} job(s)...",
        )
        db_tools = DbTools(db)
        writer = build_writer_agent(
            model_name=ui_settings["writer_model"],
            prompts_dir=PROMPTS_DIR,
            db_tools=db_tools,
            after_model_callback=clean_agent_response_callback,
        )
        payload = {
            "profile": profile,
            "jobs_to_draft": candidates,
        }
        events_count = await _run_adk_agent(
            agent=writer,
            app_name="AutomJobSearcher",
            prompt_text=(
                "Write plain-text Cover Letters (CL) and short form messages strictly in each job's detected `language`, "
                "obeying all `do_not_invent` rules, and save each via `save_job_draft(job_id, cover_letter_text, short_message)`.\n"
                + json.dumps(payload, ensure_ascii=False)
            ),
            runner=runner,
        )
        db.finish_run(
            run_id,
            "completed",
            f"Write CL finished for {len(candidates)} job(s) ({events_count} agent steps).",
        )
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
    """Stage 3: Run local browser-use form filling for approved or selected jobs."""
    run_id = db.create_run("apply")
    try:
        profile = profile_store.load_profile()
        available_cvs = profile_store.list_cvs()
        if not available_cvs:
            raise RuntimeError("No CV PDF uploaded. Upload a CV in Profile & CV before applying.")

        ui_settings = db.get_settings()
        auto_submit = bool(ui_settings.get("auto_submit", False))
        model_name = ui_settings.get("applier_model", "gemini-3.5-flash-lite")
        browser_mode = str(ui_settings.get("browser_mode", "chromium"))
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
                f"Stage 3 (Apply): opening {browser_mode} for #{job['id']}: {job['title']} ({job['company']}) [CV: {cv_path.name}]",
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
                browser_mode=browser_mode,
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
