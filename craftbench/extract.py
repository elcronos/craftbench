"""Pulling structured answers out of prose.

Models wrap answers in markdown, prefix them with "Sure, here's...", or emit two
code blocks when one was asked for. Graders should score the *content*, not the
packaging, so all of that normalisation happens here and nowhere else.
"""

from __future__ import annotations

import json
import re

_FENCE_RE = re.compile(
    r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\r?\n(.*?)```",
    re.DOTALL,
)

_LANG_ALIASES = {
    "py": "python",
    "python3": "python",
    "sqlite": "sql",
    "postgresql": "sql",
    "psql": "sql",
    "js": "javascript",
}


def _blocks(text: str) -> list[tuple[str, str]]:
    out = []
    for lang, body in _FENCE_RE.findall(text or ""):
        lang = _LANG_ALIASES.get(lang.strip().lower(), lang.strip().lower())
        out.append((lang, body))
    return out


def extract_code(text: str, lang: str = "python") -> str:
    """Return the code the model intended as its answer.

    Preference order: last fenced block tagged with ``lang`` (models often show a
    broken example first and the fix second), then the last untagged block, then
    the whole response on the assumption it is bare code.
    """
    blocks = _blocks(text)
    if not blocks:
        return (text or "").strip()
    tagged = [body for tag, body in blocks if tag == lang]
    if tagged:
        return tagged[-1].strip()
    untagged = [body for tag, body in blocks if tag == ""]
    if untagged:
        return untagged[-1].strip()
    return blocks[-1][1].strip()


def extract_sql(text: str) -> str:
    sql = extract_code(text, "sql")
    # Strip a trailing prose paragraph if the model returned bare SQL plus commentary.
    return sql.strip().rstrip(";").strip() if sql else ""


def _balanced_span(text: str, opener: str, closer: str) -> str | None:
    depth = 0
    start = -1
    in_str: str | None = None
    escape = False
    for i, ch in enumerate(text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in "\"'":
            in_str = ch
            continue
        if ch == opener:
            if depth == 0:
                start = i
            depth += 1
        elif ch == closer and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                return text[start : i + 1]
    return None


def extract_json(text: str) -> object:
    """Best-effort JSON parse of a model response.

    Raises ``ValueError`` with the offending text when nothing parses, which the
    grader turns into a zero rather than a crashed run.
    """
    candidates: list[str] = []
    for tag, body in _blocks(text or ""):
        if tag in ("json", "json5", ""):
            candidates.append(body)
    candidates.append(text or "")

    for cand in candidates:
        cand = cand.strip()
        if not cand:
            continue
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            pass
        for opener, closer in (("{", "}"), ("[", "]")):
            span = _balanced_span(cand, opener, closer)
            if span:
                try:
                    return json.loads(span)
                except json.JSONDecodeError:
                    continue
    raise ValueError(f"no parseable JSON in response (first 200 chars: {(text or '')[:200]!r})")


_NUM_RE = r"[-+]?\d[\d,_]*(?:\.\d+)?(?:[eE][-+]?\d+)?"


def _clean_number(raw: str) -> float:
    return float(raw.replace(",", "").replace("_", ""))


def find_labelled_number(text: str, label: str) -> float | None:
    """Find ``label: 1234`` / ``label = 1.2e-3`` / ``**label** is 42`` in free text.

    Used by the numeric grader so a case can ask for several quantities in prose
    without forcing a JSON envelope.
    """
    if not text:
        return None
    # Allow a short run of anything except digits and newlines between the label
    # and its value, so "**sample size** is 49,856" matches while "sample size"
    # cannot reach past an intervening number onto a later one.
    pattern = re.compile(
        rf"{re.escape(label)}[^\n\d]{{0,15}}?({_NUM_RE})\s*(%?)",
        re.IGNORECASE,
    )
    m = pattern.search(text)
    if not m:
        return None
    value = _clean_number(m.group(1))
    return value


def all_numbers(text: str) -> list[float]:
    return [_clean_number(m) for m in re.findall(_NUM_RE, text or "")]


def normalise_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())
