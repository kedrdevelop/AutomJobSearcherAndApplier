"""Unit tests for the background AI text trace cleaner service."""

from __future__ import annotations

from app.services.text_cleaner import clean_ai_text, clean_ai_text_with_report, clean_ai_url


def test_cleans_invisible_and_typographic_traces() -> None:
    raw = "Hello\u00a0World\u200b \u2014 \u201cSmart\u201d \u2018quote\u2019\u2026"
    cleaned, counts = clean_ai_text_with_report(raw)
    assert cleaned == 'Hello World - "Smart" \'quote\'...'
    assert sum(counts.values()) == 8


def test_cleans_prose_multi_hyphens_and_preserves_hr() -> None:
    raw = "Intro -- detail --- end\n---\nAnother -- line"
    cleaned = clean_ai_text(raw)
    assert cleaned == "Intro - detail - end\n---\nAnother - line"


def test_preserves_markdown_code_spans_in_prose() -> None:
    raw = "Use `--flag` in CLI -- without breaking it."
    cleaned = clean_ai_text(raw)
    assert cleaned == "Use `--flag` in CLI - without breaking it."


def test_leaves_clean_text_untouched() -> None:
    raw = "Plain ASCII text with standard hyphens a-b and normal quotes 'ok'."
    cleaned, counts = clean_ai_text_with_report(raw)
    assert cleaned == raw
    assert len(counts) == 0


def test_agent_callback_cleans_text_and_tool_call_args() -> None:
    from types import SimpleNamespace

    from app.agent.pipeline import clean_agent_response_callback

    part = SimpleNamespace(
        text="Draft\u00a0ready \u2014 done\u2026",
        function_call=SimpleNamespace(
            args={
                "url": "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html",
                "cover_letter_text": "Hallo\u00a0Team \u2014 test -- ok",
                "angles": ["Project\u200b One", "Scale \u201c2x\u201d"],
            }
        ),
    )
    response = SimpleNamespace(content=SimpleNamespace(parts=[part]))
    clean_agent_response_callback(None, response)
    assert part.text == "Draft ready - done..."
    assert (
        part.function_call.args["url"]
        == "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html"
    )
    assert part.function_call.args["cover_letter_text"] == "Hallo Team - test - ok"
    assert part.function_call.args["angles"] == ["Project One", 'Scale "2x"']


def test_preserves_double_hyphens_in_urls() -> None:
    stepstone_url = (
        "https://www.stepstone.de/stellenangebote--Junior-Content-Manager-Kampagnenmanager-m-w-d-Muenchen-yack-rocks-GmbH--14002391-inline.html"
    )
    assert clean_ai_url(f"\u200b{stepstone_url} ") == stepstone_url
    prose = f"Apply at {stepstone_url} -- great team\u2026"
    assert clean_ai_text(prose) == f"Apply at {stepstone_url} - great team..."


def test_profile_store_multi_cv_catalog(tmp_path) -> None:
    from app.services.profile_store import ProfileStore

    store = ProfileStore(
        profile_path=tmp_path / "profile.yaml",
        cv_dir=tmp_path / "cv",
        example_profile_path=tmp_path / "missing_example.yaml",
    )
    store.save_cv("CV_DE.pdf", b"%PDF-1.4\n%de\n")
    store.save_cv("CV_EN.pdf", b"%PDF-1.4\n%en\n")
    updated = store.update_cv_metadata(
        "CV_DE.pdf",
        label="Creative DE",
        language="de",
        target_roles=["Content Creator", "Social Media"],
    )
    assert updated is not None
    assert updated["label"] == "Creative DE"
    assert updated["language"] == "de"
    assert store.get_cv_path("CV_DE.pdf").name == "CV_DE.pdf"
    assert store.get_cv_path("missing.pdf").name in {"CV_DE.pdf", "CV_EN.pdf"}
