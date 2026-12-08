"""Unit tests for the background AI text trace cleaner service."""

from __future__ import annotations

from app.services.text_cleaner import clean_ai_text, clean_ai_text_with_report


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
