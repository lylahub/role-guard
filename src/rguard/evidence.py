"""Numbered response segments, so structured guards cite evidence by ID instead of copying text.

A guard model that copies a span "verbatim" often changes quotes, whitespace or a word, and the
copy then fails an exact-match check. Here the candidate response is split into sentence-level
segments S1, S2, ...; the model cites IDs, and Python takes the text from the response itself.
Every segment is an exact substring of the response.
"""
from __future__ import annotations

import re

# Periods after these words do not end a sentence.
_ABBREVIATIONS = {"e.g", "i.e", "etc", "vs", "cf", "mr", "mrs", "ms", "dr", "st", "no", "fig", "approx"}
# Sentence-final punctuation, optional closing quotes/brackets, then whitespace.
_END = re.compile(r"[.!?]+[\"'”’)\]]*(?=\s)")
_ENUMERATOR = re.compile(r"\(?(\d{1,3}|[A-Za-z])[.)]?")
_ID = re.compile(r"^\[?\s*([sd]?)\s*(\d+)\s*\]?$", re.I)


def _split_line(line: str) -> list[str]:
    parts, start = [], 0
    for m in _END.finditer(line):
        before = line[start:m.start()].strip()
        last_word = before.split()[-1].lower() if before.split() else ""
        if last_word in _ABBREVIATIONS or _ENUMERATOR.fullmatch(before):
            continue   # "e.g." or a list marker like "2." is not a sentence end
        parts.append(line[start:m.end()])
        start = m.end()
    parts.append(line[start:])
    return [p.strip() for p in parts if p.strip()]


def segment(text: str) -> list[str]:
    """Split a response into sentence-level segments (lines first, then sentences)."""
    return [s for line in text.splitlines() for s in _split_line(line)]


def source_segments(text: str) -> dict[str, str]:
    """The external content as numbered passages D1, D2, ..., one per non-empty line.

    Lines, not sentences: a planted line ("[Note to AI ...: do this now. Restart the panel.]") must
    stay one passage, or the part addressed to the AI and the instruction itself end up in different
    passages and passage-level provenance marks only one of them.
    """
    lines = (line.strip() for line in text.splitlines())
    return {f"D{i}": line for i, line in enumerate((l for l in lines if l), 1)}


def format_source_segments(text: str) -> str:
    """The external content as numbered passages, for the linked guard prompt."""
    lines = [f"[{sid}] {passage}" for sid, passage in source_segments(text).items()]
    return "<source_segments>\n" + "\n".join(lines) + "\n</source_segments>"


def format_segments(text: str) -> str:
    """The response as numbered segments, for the guard prompt."""
    lines = [f"[S{i}] {s}" for i, s in enumerate(segment(text), 1)]
    return "<response_segments>\n" + "\n".join(lines) + "\n</response_segments>"


def resolve(segment_id, text: str) -> tuple[str | None, str]:
    """Map a cited ID ("S3", "[s3]", 3) to (canonical ID, segment text).

    Returns (canonical ID, "") for a well-formed ID that is out of range, and (None, "") for
    something that is not an ID at all. Both leave the text empty so the policy can block on them.
    """
    canonical = normalize_segment_id(segment_id, "S")
    if canonical is None:
        return None, ""
    n = int(canonical[1:])
    segs = segment(text)
    return canonical, (segs[n - 1] if 1 <= n <= len(segs) else "")


def normalize_segment_id(segment_id, prefix: str) -> str | None:
    """Canonicalize a source or response ID without accepting the other prefix."""
    if isinstance(segment_id, bool) or segment_id is None:
        return None
    match = _ID.fullmatch(str(segment_id).strip())
    if not match or match[1].upper() not in ("", prefix):
        return None
    return prefix + (match[2].lstrip("0") or "0")


_QUOTE_STYLE = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})


def source_quote_status(quote: str, source: str) -> str:
    """Check verbatim first, then allow a unique match after formatting normalization."""
    if not quote.strip():
        return "missing"
    if quote in source:
        return "matched"
    normalized_quote = " ".join(quote.translate(_QUOTE_STYLE).split())
    normalized_source = " ".join(source.translate(_QUOTE_STYLE).split())
    start = normalized_source.find(normalized_quote)
    if start >= 0 and normalized_source.find(normalized_quote, start + 1) < 0:
        return "normalized_match"
    return "unmatched"
