"""Turning stored runs into something you can read and act on.

Three views, because they answer different questions:

* ``report``      - what did this model get wrong, specifically?
* ``compare``     - what changed between these two runs, case by case?
* ``leaderboard`` - which model should we ship, and what does it cost?
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from typing import Any, Iterable

from .store import connect, get_results, get_run, list_runs
from .types import AREAS


def md_table(headers: list[str], rows: Iterable[Iterable[Any]]) -> str:
    rows = [[("" if c is None else str(c)) for c in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    out = ["| " + " | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)) + " |",
           "|" + "|".join("-" * (w + 2) for w in widths) + "|"]
    for row in rows:
        out.append("| " + " | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) + " |")
    return "\n".join(out)


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _aggregate(results: list[dict[str, Any]], key: str) -> dict[str, dict[str, float]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        buckets[r[key]].append(r)
    return {
        k: {
            "n": len(v),
            "score": sum(x["score"] for x in v) / len(v),
            "pass_rate": sum(x["passed"] for x in v) / len(v),
            "cost": sum(x["cost_usd"] or 0 for x in v),
        }
        for k, v in sorted(buckets.items())
    }


def run_report(run_id: str, *, verbose: bool = False) -> str:
    conn = connect()
    try:
        meta = get_run(run_id, conn)
        if not meta:
            return f"No run found matching {run_id!r}."
        run_id = meta["run_id"]
        results = get_results(run_id, conn)
    finally:
        conn.close()

    if not results:
        return f"Run {run_id} has no results."

    lines = [
        f"# CraftBench run `{run_id}`",
        "",
        f"- **model**: `{meta['model']}`  ·  **scaffold**: `{meta['scaffold']}`",
        f"- **when**: {meta['created_at']}  (**{meta['duration_s']:.0f}s**, "
        f"{meta['cache_hits']} cached responses)",
        f"- **selection**: {meta['selector']}  ·  suite hash `{meta['suite_hash']}`",
        f"- **judge**: {meta['judge_model'] if meta['judge_enabled'] else 'disabled'}",
        f"- **cost**: ${meta['cost_usd']:.4f}",
        "",
        f"## Overall: {pct(meta['score'])} mean score, "
        f"{meta['n_passed']}/{meta['n_cases']} cases passed",
        "",
        "### By area",
        "",
    ]

    by_area = _aggregate(results, "area")
    lines.append(md_table(
        ["Area", "Cases", "Mean score", "Pass rate"],
        [[AREAS.get(a, a), v["n"], pct(v["score"]), pct(v["pass_rate"])]
         for a, v in by_area.items()],
    ))

    lines += ["", "### By category", ""]
    by_cat = _aggregate(results, "category")
    lines.append(md_table(
        ["Category", "Cases", "Mean score", "Pass rate"],
        [[c, v["n"], pct(v["score"]), pct(v["pass_rate"])] for c, v in by_cat.items()],
    ))

    failures = [r for r in results if not r["passed"]]
    if failures:
        lines += ["", f"### Failures ({len(failures)})", ""]
        for r in failures:
            why = r["error"] or "; ".join(
                f"{g['name']}={g['score']:.2f} ({g['reason'][:120]})"
                for g in r["graders"] if g["score"] < 1.0 and not g.get("skipped")
            )
            lines.append(f"- **{r['case_id']}** ({r['score']:.2f}) - {why or 'below threshold'}")
    else:
        lines += ["", "### Failures", "", "None - every selected case passed."]

    if verbose:
        lines += ["", "### Per-case detail", ""]
        lines.append(md_table(
            ["Case", "Score", "Passed", "Latency", "Cost", "Graders"],
            [[r["case_id"], f"{r['score']:.2f}", "yes" if r["passed"] else "NO",
              f"{r['latency_ms'] / 1000:.1f}s", f"${r['cost_usd']:.4f}",
              ", ".join(f"{g['name']}:{g['score']:.2f}" for g in r["graders"])]
             for r in results],
        ))

    return "\n".join(lines)


def compare_runs(run_ids: list[str], *, level: str = "category") -> str:
    conn = connect()
    try:
        metas = []
        for rid in run_ids:
            m = get_run(rid, conn)
            if not m:
                return f"No run found matching {rid!r}."
            metas.append(m)
        data = {m["run_id"]: get_results(m["run_id"], conn) for m in metas}
    finally:
        conn.close()

    lines = ["# CraftBench comparison", ""]
    lines.append(md_table(
        ["Run", "Model", "Scaffold", "Cases", "Mean score", "Pass rate", "Cost",
         "Suite hash", "Judge"],
        [[m["run_id"][:26], m["model"], m["scaffold"], m["n_cases"], pct(m["score"]),
          pct((m["n_passed"] or 0) / max(m["n_cases"] or 1, 1)), f"${m['cost_usd']:.4f}",
          m["suite_hash"], "on" if m["judge_enabled"] else "off"] for m in metas],
    ))

    scaffolds = {m["scaffold"] for m in metas}
    models = {m["model"] for m in metas}
    if len(scaffolds) > 1:
        note = ("These runs used **different scaffolds**"
                + (", holding the model fixed — so the difference is what the scaffold "
                   "buys, not a model difference." if len(models) == 1
                   else " *and* different models, so the two effects are confounded. "
                        "Compare one variable at a time."))
        lines += ["", f"> [!NOTE]", f"> {note}"]

    warnings = []
    hashes = {m["suite_hash"] for m in metas}
    if len(hashes) > 1:
        warnings.append(
            "Runs used **different suite versions** - a case changed between them, so "
            "differences may be the eval moving rather than the model."
        )
    if len({m["harness_version"] for m in metas}) > 1:
        warnings.append("Runs used **different harness versions**; scoring semantics may differ.")
    if len({bool(m["judge_enabled"]) for m in metas}) > 1:
        warnings.append("One run had the judge disabled; judged graders were skipped there.")
    if warnings:
        lines += ["", "> [!WARNING]", *[f"> - {w}" for w in warnings]]

    key = "category" if level == "category" else "area"
    aggs = {rid: _aggregate(res, key) for rid, res in data.items()}
    all_keys = sorted({k for a in aggs.values() for k in a})
    headers = [key.title()] + [m["model"] for m in metas]
    if len(metas) == 2:
        headers.append("Δ")

    rows = []
    for k in all_keys:
        row = [k]
        vals = []
        for m in metas:
            v = aggs[m["run_id"]].get(k)
            vals.append(v["score"] if v else None)
            row.append(pct(v["score"]) if v else "-")
        if len(metas) == 2 and None not in vals:
            delta = vals[1] - vals[0]
            row.append(f"{'+' if delta >= 0 else ''}{100 * delta:.1f}pp")
        rows.append(row)
    lines += ["", f"## By {key}", "", md_table(headers, rows)]

    if len(metas) == 2:
        a, b = metas[0]["run_id"], metas[1]["run_id"]
        sa = {r["case_id"]: r for r in data[a]}
        sb = {r["case_id"]: r for r in data[b]}
        shared = sorted(set(sa) & set(sb))
        regressions = [c for c in shared if sa[c]["passed"] and not sb[c]["passed"]]
        fixes = [c for c in shared if not sa[c]["passed"] and sb[c]["passed"]]
        lines += ["", "## Case-level movement", ""]
        lines.append(f"- **Newly passing** ({len(fixes)}): "
                     + (", ".join(f"`{c}`" for c in fixes) or "none"))
        lines.append(f"- **Newly failing** ({len(regressions)}): "
                     + (", ".join(f"`{c}`" for c in regressions) or "none"))
        only_a, only_b = sorted(set(sa) - set(sb)), sorted(set(sb) - set(sa))
        if only_a or only_b:
            lines.append(f"- Not comparable: {len(only_a)} case(s) only in the first run, "
                         f"{len(only_b)} only in the second.")
    return "\n".join(lines)


def leaderboard(*, select: str = "best", limit_runs: int = 200,
                tag: str | None = None) -> str:
    conn = connect()
    try:
        runs = list_runs(conn, limit=limit_runs)
        if tag:
            runs = [r for r in runs if tag in json.loads(r.get("tags") or "[]")]
        if not runs:
            return "No runs recorded yet. Try: `craftbench run --model mock:reference`."

        # A score belongs to the (model, scaffold) pair, so that is the unit here.
        chosen: dict[tuple[str, str], dict[str, Any]] = {}
        for r in runs:
            key = (r["model"], r["scaffold"] or "blind")
            cur = chosen.get(key)
            if cur is None:
                chosen[key] = r
            elif select == "best" and (r["score"] or 0) > (cur["score"] or 0):
                chosen[key] = r
            elif select == "latest" and r["created_at"] > cur["created_at"]:
                chosen[key] = r

        rows = []
        for (model, scaffold), meta in chosen.items():
            res = get_results(meta["run_id"], conn)
            by_area = _aggregate(res, "area")
            cost = meta["cost_usd"] or 0.0
            rows.append({
                "model": model,
                "scaffold": scaffold,
                "run_id": meta["run_id"],
                "score": meta["score"] or 0.0,
                "pass_rate": (meta["n_passed"] or 0) / max(meta["n_cases"] or 1, 1),
                "n": meta["n_cases"],
                "cost": cost,
                "areas": {a: v["score"] for a, v in by_area.items()},
                "suite_hash": meta["suite_hash"],
            })
    finally:
        conn.close()

    rows.sort(key=lambda r: r["score"], reverse=True)
    headers = ["#", "Model", "Scaffold", "Overall", "Pass",
               *[AREAS[a].split()[0] for a in AREAS], "Cases", "Cost", "$/100 cases"]
    table = []
    for i, r in enumerate(rows, 1):
        per_100 = (r["cost"] / r["n"] * 100) if r["n"] else 0.0
        table.append([
            i, r["model"], r["scaffold"], pct(r["score"]), pct(r["pass_rate"]),
            *[pct(r["areas"][a]) if a in r["areas"] else "-" for a in AREAS],
            r["n"], f"${r['cost']:.3f}", f"${per_100:.2f}",
        ])

    out = [f"# CraftBench leaderboard ({select} run per model x scaffold)", "",
           md_table(headers, table)]

    # The headline for "which model + scaffold should we ship": how much each
    # model gains from being able to check its own work, and what that costs.
    by_model: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by_model[r["model"]][r["scaffold"]] = r
    paired = {m: s for m, s in by_model.items() if "blind" in s and "tools" in s}
    if paired:
        delta_rows = []
        for model, s in sorted(paired.items(),
                               key=lambda kv: kv[1]["tools"]["score"], reverse=True):
            blind, tools = s["blind"], s["tools"]
            gain = tools["score"] - blind["score"]
            cost_ratio = (tools["cost"] / blind["cost"]) if blind["cost"] else float("nan")
            delta_rows.append([
                model, pct(blind["score"]), pct(tools["score"]),
                f"{'+' if gain >= 0 else ''}{100 * gain:.1f}pp",
                f"${blind['cost']:.3f}", f"${tools['cost']:.3f}",
                "-" if cost_ratio != cost_ratio else f"{cost_ratio:.1f}x",
            ])
        out += [
            "", "## Scaffold effect (same model, with and without tools)", "",
            md_table(["Model", "Blind", "Tools", "Gain", "Blind cost", "Tools cost",
                      "Cost ratio"], delta_rows),
            "",
            "A large gain means the model uses feedback well and is worth pairing with "
            "an agentic harness; a small one means it is already near its ceiling first "
            "try, and the extra tokens buy little.",
        ]

    if len({r["suite_hash"] for r in rows}) > 1:
        out += ["", "> [!WARNING]",
                "> Runs in this table used different suite versions; re-run the older "
                "ones to compare fairly."]
    return "\n".join(out) + "\n"


def results_csv(run_id: str) -> str:
    results = get_results(get_run(run_id)["run_id"])
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["run_id", "case_id", "category", "area", "attempt", "score", "passed",
                "latency_ms", "cost_usd", "case_hash", "error"])
    for r in results:
        w.writerow([run_id, r["case_id"], r["category"], r["area"], r["attempt"],
                    f"{r['score']:.4f}", int(r["passed"]), r["latency_ms"],
                    f"{r['cost_usd'] or 0:.6f}", r["case_hash"], r["error"] or ""])
    return buf.getvalue()


HTML_TEMPLATE = """<!doctype html>
<meta charset="utf-8"><title>CraftBench - {title}</title>
<style>
 :root {{ color-scheme: light dark; }}
 body {{ font: 15px/1.55 ui-sans-serif, system-ui, -apple-system, sans-serif;
        margin: 2rem auto; max-width: 68rem; padding: 0 1rem; }}
 table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; font-size: 14px; }}
 th, td {{ border: 1px solid #8884; padding: .4rem .6rem; text-align: left; }}
 th {{ background: #8881; }}
 code {{ background: #8881; padding: .1rem .3rem; border-radius: 3px; }}
 blockquote {{ border-left: 3px solid #e9a; padding-left: .8rem; color: #b74; }}
 .bar {{ display:inline-block; height:.7em; background:#4a9; vertical-align:middle; }}
</style>
<body>
{body}
</body>
"""


def to_html(markdown: str, title: str = "report") -> str:
    """Minimal markdown -> HTML good enough for tables, headings and lists."""
    html: list[str] = []
    in_table = False
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            tag = "th" if not in_table else "td"
            if not in_table:
                html.append("<table>")
                in_table = True
            html.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>")
            continue
        if in_table:
            html.append("</table>")
            in_table = False
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            html.append(f"<h{level}>{stripped[level:].strip()}</h{level}>")
        elif stripped.startswith(">"):
            html.append(f"<blockquote>{stripped.lstrip('> ')}</blockquote>")
        elif stripped.startswith("- "):
            html.append(f"<li>{stripped[2:]}</li>")
        elif stripped:
            html.append(f"<p>{stripped}</p>")
    if in_table:
        html.append("</table>")
    body = "\n".join(html)
    for a, b in (("**", "<strong>"), ("`", "<code>")):
        pass  # keep it simple: bold/code markers are rare in the generated tables
    return HTML_TEMPLATE.format(title=title, body=body)
