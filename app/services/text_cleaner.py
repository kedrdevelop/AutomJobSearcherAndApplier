"""Lightweight background service for deterministic cleaning of AI text traces.

Ported from the text-mode pipeline of `clean_ai_traces.py` without GUI/Tkinter
or code-mode branching. Intended to sanitize all LLM/agent text outputs before
persisting, rendering PDFs, or inserting into application forms.
"""

from __future__ import annotations

from collections import Counter
import re
import unicodedata

EXOTIC_SPACES = {
    "\u00a0",  # NO-BREAK SPACE
    "\u1680",  # OGHAM SPACE MARK
    "\u2000",  # EN QUAD
    "\u2001",  # EM QUAD
    "\u2002",  # EN SPACE
    "\u2003",  # EM SPACE
    "\u2004",  # THREE-PER-EM SPACE
    "\u2005",  # FOUR-PER-EM SPACE
    "\u2006",  # SIX-PER-EM SPACE
    "\u2007",  # FIGURE SPACE
    "\u2008",  # PUNCTUATION SPACE
    "\u2009",  # THIN SPACE
    "\u200a",  # HAIR SPACE
    "\u202f",  # NARROW NO-BREAK SPACE
    "\u205f",  # MEDIUM MATHEMATICAL SPACE
    "\u3000",  # IDEOGRAPHIC SPACE
}

LINE_SEPARATORS = {
    "\u2028",  # LINE SEPARATOR
    "\u2029",  # PARAGRAPH SEPARATOR
}

DOUBLE_QUOTES = {
    "\u201c",  # LEFT DOUBLE QUOTATION MARK
    "\u201d",  # RIGHT DOUBLE QUOTATION MARK
    "\u201e",  # DOUBLE LOW-9 QUOTATION MARK
    "\u201f",  # DOUBLE HIGH-REVERSED-9 QUOTATION MARK
    "\u00ab",  # LEFT-POINTING DOUBLE ANGLE QUOTATION MARK
    "\u00bb",  # RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK
}

SINGLE_QUOTES = {
    "\u2018",  # LEFT SINGLE QUOTATION MARK
    "\u2019",  # RIGHT SINGLE QUOTATION MARK
    "\u201a",  # SINGLE LOW-9 QUOTATION MARK
    "\u201b",  # SINGLE HIGH-REVERSED-9 QUOTATION MARK
    "\u2032",  # PRIME
}

TYPOGRAPHIC_DASHES = {
    "\u2012",  # FIGURE DASH
    "\u2013",  # EN DASH
    "\u2014",  # EM DASH
    "\u2015",  # HORIZONTAL BAR
    "\u2212",  # MINUS SIGN
}

ELLIPSIS_CHARS = {
    "\u2026",  # HORIZONTAL ELLIPSIS
}

EXPLICIT_INVISIBLE_CHARS = {
    "\u00ad",  # SOFT HYPHEN
    "\u061c",  # ARABIC LETTER MARK
    "\u180e",  # MONGOLIAN VOWEL SEPARATOR
    "\u200b",  # ZERO WIDTH SPACE
    "\u200c",  # ZERO WIDTH NON-JOINER
    "\u200d",  # ZERO WIDTH JOINER
    "\u200e",  # LEFT-TO-RIGHT MARK
    "\u200f",  # RIGHT-TO-LEFT MARK
    "\u2060",  # WORD JOINER
    "\ufeff",  # ZERO WIDTH NO-BREAK SPACE (BOM)
}

# Match Markdown fenced code blocks, inline code spans, or http(s) URLs so prose-only
# hyphen collapsing never mutates CLI flags or double-dash URLs (e.g. StepStone).
MARKDOWN_CODE_OR_URL_PATTERN = re.compile(
    r"(?m)^[ \t]*(`{3,})[^\n]*(?:\r?\n[\s\S]*?^[ \t]*\1[ \t]*$|\r?\n[\s\S]*\Z)"
    r"|(`+)([^\n]*?)\2"
    r"|https?://[^\s<>)\"']+"
)
HORIZONTAL_RULE_PATTERN = re.compile(r"^[ \t]*-{3,}[ \t]*$")
PROSE_MULTI_HYPHEN_PATTERN = re.compile(r"-{2,}")


def is_invisible_or_format_char(ch: str) -> bool:
    """Return True if the character is an invisible, bidi, selector, or tag char."""
    if ch in EXPLICIT_INVISIBLE_CHARS:
        return True
    code = ord(ch)
    if 0x202A <= code <= 0x202E:
        return True
    if 0x2061 <= code <= 0x2064:
        return True
    if 0x2066 <= code <= 0x206F:
        return True
    if 0xFE00 <= code <= 0xFE0F:
        return True
    if 0xE0000 <= code <= 0xE007F:
        return True
    if 0xE0100 <= code <= 0xE01EF:
        return True
    if unicodedata.category(ch) == "Cf":
        return True
    return False


def _clean_common_characters(text: str, report_counts: Counter) -> str:
    """Replace invisible and typographic AI-trace characters with plain ASCII equivalents."""
    output_chars: list[str] = []
    for ch in text:
        if is_invisible_or_format_char(ch):
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, "removed (invisible/format)")] += 1
            continue
        if ch in EXOTIC_SPACES:
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, "replaced with ASCII space")] += 1
            output_chars.append(" ")
            continue
        if ch in LINE_SEPARATORS:
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, "replaced with newline")] += 1
            output_chars.append("\n")
            continue
        if ch in DOUBLE_QUOTES:
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, 'replaced with \'"\'')] += 1
            output_chars.append('"')
            continue
        if ch in SINGLE_QUOTES:
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, "replaced with \"'\"")] += 1
            output_chars.append("'")
            continue
        if ch in TYPOGRAPHIC_DASHES:
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, "replaced with '-'")] += 1
            output_chars.append("-")
            continue
        if ch in ELLIPSIS_CHARS:
            name = unicodedata.name(ch, "UNKNOWN CHARACTER")
            report_counts[(f"U+{ord(ch):04X}", name, "replaced with '...'")] += 1
            output_chars.append("...")
            continue
        output_chars.append(ch)
    return "".join(output_chars)


def _clean_prose_hyphens(prose_segment: str, report_counts: Counter) -> str:
    """Replace '--'/'---' dashes in prose lines while keeping Markdown HR lines."""
    cleaned_lines: list[str] = []
    for line in prose_segment.splitlines(keepends=True):
        if line.endswith("\r\n"):
            line_body = line[:-2]
            line_ending = "\r\n"
        elif line.endswith("\n") or line.endswith("\r"):
            line_body = line[:-1]
            line_ending = line[-1]
        else:
            line_body = line
            line_ending = ""

        if HORIZONTAL_RULE_PATTERN.match(line_body):
            cleaned_lines.append(line)
            continue

        def replace_hyphens(match: re.Match[str]) -> str:
            token = match.group(0)
            report_counts[("PROSE", f"multi-hyphen '{token}'", "replaced with '-'")] += 1
            return "-"

        new_body = PROSE_MULTI_HYPHEN_PATTERN.sub(replace_hyphens, line_body)
        cleaned_lines.append(new_body + line_ending)
    return "".join(cleaned_lines)


def _clean_text_mode_prose(text: str, report_counts: Counter) -> str:
    """Apply prose hyphen cleanup outside Markdown code blocks, spans, and URLs."""
    parts: list[str] = []
    cursor = 0
    for match in MARKDOWN_CODE_OR_URL_PATTERN.finditer(text):
        if match.start() > cursor:
            parts.append(_clean_prose_hyphens(text[cursor:match.start()], report_counts))
        parts.append(match.group(0))
        cursor = match.end()
    if cursor < len(text):
        parts.append(_clean_prose_hyphens(text[cursor:], report_counts))
    return "".join(parts)


def clean_ai_url(url: str) -> str:
    """Strip invisible/format characters from a URL without ever altering `--` or quotes."""
    if not url:
        return url
    return "".join(
        " " if ch in EXOTIC_SPACES else ch
        for ch in url
        if not is_invisible_or_format_char(ch)
    ).strip()


def clean_ai_text_with_report(text: str) -> tuple[str, Counter]:
    """Clean deterministic AI traces in prose text and return (cleaned_text, report_counts)."""
    if not text:
        return text, Counter()
    report_counts: Counter = Counter()
    cleaned = _clean_common_characters(text, report_counts)
    cleaned = _clean_text_mode_prose(cleaned, report_counts)
    return cleaned, report_counts


def clean_ai_text(text: str) -> str:
    """Return text cleaned of deterministic AI Unicode and typography traces."""
    cleaned, _ = clean_ai_text_with_report(text)
    return cleaned
