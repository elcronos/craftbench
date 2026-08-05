"""Field-level matching of JSON answers.

Diagnosis-style evals ("which three things are wrong with this pipeline") are the
ones most often graded by an LLM judge and most often graded badly. Asking for a
JSON envelope with a fixed vocabulary instead makes them exact, free, and
reproducible - at the cost of writing an alias table, which is a much better
place to spend effort than a rubric.
"""

from __future__ import annotations

import re
from typing import Any

from ..extract import extract_json, normalise_text
from . import GradingContext, register
from ..types import GraderSpec

_TOKEN_RE = re.compile(r"[^.\[\]]+|\[\d+\]")


def get_path(obj: Any, path: str) -> Any:
    """``a.b[0].c`` -> value, or ``None`` when any hop is missing."""
    if not path or path == ".":
        return obj
    cur = obj
    for token in _TOKEN_RE.findall(path):
        if token.startswith("["):
            idx = int(token[1:-1])
            if not isinstance(cur, (list, tuple)) or idx >= len(cur):
                return None
            cur = cur[idx]
        else:
            if isinstance(cur, dict):
                if token not in cur:
                    return None
                cur = cur[token]
            else:
                return None
    return cur


def canon(value: Any, aliases: dict[str, list[str]] | None = None) -> str:
    """Normalise a label so wording differences do not decide the score."""
    s = normalise_text(str(value))
    s = re.sub(r"[\s_\-]+", "_", s)
    s = s.strip("_.,;:!?")
    if aliases:
        for canonical, variants in aliases.items():
            pool = {canon(canonical), *(canon(v) for v in variants)}
            if s in pool:
                return canon(canonical)
    return s


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _f1(actual: set[str], expected: set[str]) -> tuple[float, dict[str, Any]]:
    if not expected:
        return (1.0 if not actual else 0.0), {}
    tp = len(actual & expected)
    precision = tp / len(actual) if actual else 0.0
    recall = tp / len(expected)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return f1, {
        "matched": sorted(actual & expected),
        "missing": sorted(expected - actual),
        "spurious": sorted(actual - expected),
        "precision": round(precision, 3),
        "recall": round(recall, 3),
    }


def _numeric_ok(actual: Any, expected: float, tol: float, rel_tol: float) -> tuple[bool, float]:
    try:
        a = float(str(actual).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return False, float("nan")
    allowed = max(abs(tol), abs(rel_tol * expected))
    return abs(a - expected) <= allowed, a


def match_field(actual: Any, rule: dict[str, Any]) -> tuple[float, str, dict[str, Any]]:
    """Score one field against one rule. Shared with the tool-trace grader."""
    kind = rule.get("match", "exact")
    expected = rule.get("value")
    aliases = rule.get("aliases")

    if kind == "exact":
        ok = canon(actual, aliases) == canon(expected, aliases)
        return float(ok), f"{actual!r} {'==' if ok else '!='} {expected!r}", {}

    if kind == "one_of":
        pool = {canon(v, aliases) for v in _as_list(expected)}
        ok = canon(actual, aliases) in pool
        return float(ok), f"{actual!r} {'in' if ok else 'not in'} {sorted(pool)}", {}

    if kind == "bool":
        truthy = actual if isinstance(actual, bool) else canon(actual) in {"true", "yes", "1"}
        ok = bool(truthy) == bool(expected)
        return float(ok), f"{truthy} vs expected {expected}", {}

    if kind == "numeric":
        tol, rel_tol = float(rule.get("tol", 0.0)), float(rule.get("rel_tol", 0.0))
        ok, parsed = _numeric_ok(actual, float(expected), tol, rel_tol)
        return float(ok), f"{parsed} vs {expected} (tol={tol}, rel_tol={rel_tol})", {}

    if kind in ("set_equal", "set_f1", "subset"):
        act = {canon(v, aliases) for v in _as_list(actual)}
        exp = {canon(v, aliases) for v in _as_list(expected)}
        if kind == "set_equal":
            ok = act == exp
            _, detail = _f1(act, exp)
            return float(ok), ("sets match" if ok else f"missing={detail['missing']} "
                               f"spurious={detail['spurious']}"), detail
        if kind == "subset":
            ok = exp <= act
            return float(ok), f"missing={sorted(exp - act)}", {"missing": sorted(exp - act)}
        score, detail = _f1(act, exp)
        return score, (f"F1={score:.2f} missing={detail.get('missing')} "
                       f"spurious={detail.get('spurious')}"), detail

    if kind in ("contains", "regex"):
        text = str(actual or "")
        flags = 0 if rule.get("case_sensitive") else re.IGNORECASE
        needles = _as_list(expected)
        hits = [
            n for n in needles
            if (re.search(str(n), text, flags) if kind == "regex"
                else str(n).lower() in text.lower())
        ]
        score = len(hits) / len(needles) if needles else 1.0
        return score, f"{len(hits)}/{len(needles)} matched", {"missing": [
            n for n in needles if n not in hits]}

    if kind == "records_f1":
        return _records_f1(actual, rule)

    raise ValueError(f"unknown match kind {kind!r}")


def _records_f1(actual: Any, rule: dict[str, Any]) -> tuple[float, str, dict[str, Any]]:
    """Micro-F1 over (record key, field, value) triples.

    Used for extraction tasks, where scoring a whole record as all-or-nothing
    throws away most of the signal: getting 9 of 10 fields right on an invoice is
    meaningfully different from getting none.
    """
    key = rule.get("key", "id")
    fields = rule.get("fields")
    tol = float(rule.get("tol", 0.0))
    rel_tol = float(rule.get("rel_tol", 0.0))
    expected_records = _as_list(rule.get("value"))

    def triples(records: Any) -> set[tuple[str, str, str]]:
        out: set[tuple[str, str, str]] = set()
        for rec in _as_list(records):
            if not isinstance(rec, dict):
                continue
            rid = canon(rec.get(key, ""))
            for fname, fval in rec.items():
                if fname == key or (fields and fname not in fields):
                    continue
                out.add((rid, canon(fname), canon(fval)))
        return out

    act, exp = triples(actual), triples(expected_records)

    # Numbers written as 1200 / 1200.00 / "1,200" are the same answer.
    if tol or rel_tol:
        remapped = set()
        for rid, fname, val in act:
            match = next(
                (e for e in exp if e[0] == rid and e[1] == fname
                 and _numeric_ok(val, _safe_float(e[2]), tol, rel_tol)[0]),
                None,
            )
            remapped.add(match if match else (rid, fname, val))
        act = remapped

    score, detail = _f1(act, exp)
    detail = {k: [list(x) if isinstance(x, tuple) else x for x in v] if isinstance(v, list) else v
              for k, v in detail.items()}
    return score, f"field-level F1={score:.2f} (P={detail.get('precision')}, "\
                  f"R={detail.get('recall')})", detail


def _safe_float(v: Any) -> float:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return float("nan")


@register("json_fields")
def json_fields(spec: GraderSpec, ctx: GradingContext) -> tuple[float, str, dict[str, Any]]:
    """Parse the response as JSON and score a list of field rules.

    config:
      fields: [{path, match, value, weight?, tol?, aliases?, required?}]
      root: optional dot-path to descend into before matching
    """
    cfg = spec.config
    try:
        payload = extract_json(ctx.output)
    except ValueError as exc:
        return 0.0, str(exc), {"parse_error": True}

    if cfg.get("root"):
        payload = get_path(payload, cfg["root"])

    rules = cfg.get("fields") or []
    if not rules:
        return 1.0, "response parsed as JSON (no field rules configured)", {}

    total_w = 0.0
    got = 0.0
    per_field = []
    for rule in rules:
        weight = float(rule.get("weight", 1.0))
        actual = get_path(payload, rule.get("path", "."))
        if actual is None and rule.get("missing_is_zero", True):
            score, reason, detail = 0.0, "field missing from response", {}
        else:
            score, reason, detail = match_field(actual, rule)
        total_w += weight
        got += weight * score
        per_field.append(
            {"path": rule.get("path"), "score": round(score, 3), "reason": reason, **detail}
        )

    final = got / total_w if total_w else 0.0
    failed = [f["path"] for f in per_field if f["score"] < 1.0]
    reason = "all fields correct" if not failed else f"issues on: {', '.join(map(str, failed))}"
    return final, reason, {"fields": per_field}
