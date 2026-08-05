"""``craftbench`` command line."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

from . import __version__
from .loader import all_cases, load_categories, select_cases
from .paths import repo_root, results_dir
from .types import AREAS

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Local-first benchmarks for software, data science, ML and AI engineering skill.",
)
data_app = typer.Typer(no_args_is_help=True, help="Build and inspect the local datasets.")
app.add_typer(data_app, name="data")

console = Console()

# Results stay on this machine unless you explicitly export them.
os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")


def _load_env_file() -> None:
    env_path = repo_root() / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


@app.callback()
def _main() -> None:
    _load_env_file()


@app.command()
def version() -> None:
    """Print the CraftBench version."""
    console.print(f"craftbench {__version__}")


# ------------------------------------------------------------------ inventory


@app.command("list")
def list_cases(
    area: list[str] = typer.Option(None, "--area", "-a", help="software|data-science|ml-engineering|ai-engineering (or swe/ds/mle/ai)"),
    category: list[str] = typer.Option(None, "--category", "-c"),
    tag: list[str] = typer.Option(None, "--tag", "-t"),
    detail: bool = typer.Option(False, "--detail", help="List individual cases."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show the eval categories and cases in the suite."""
    cats = load_categories()
    cases = select_cases(all_cases(), areas=area, categories=category, tags=tag)
    keep = {c.category for c in cases}

    if as_json:
        payload = [
            {
                "category": cat.id, "area": cat.area, "title": cat.title,
                "description": cat.description,
                "cases": [
                    {"id": c.id, "title": c.title, "difficulty": c.difficulty, "tags": c.tags,
                     "graders": [g.type for g in c.graders], "uses_judge": c.uses_judge,
                     "agentic": c.is_agentic, "hash": c.content_hash}
                    for c in cat.cases if c in cases
                ],
            }
            for cat in cats if cat.id in keep
        ]
        console.print_json(json.dumps(payload))
        return

    table = Table(title=f"CraftBench suite - {len(keep)} categories, {len(cases)} cases")
    table.add_column("Area", style="cyan")
    table.add_column("Category", style="bold")
    table.add_column("Cases", justify="right")
    table.add_column("Graders", style="dim")
    table.add_column("Judge?", justify="center")

    for cat in cats:
        if cat.id not in keep:
            continue
        mine = [c for c in cat.cases if c in cases]
        graders = sorted({g.type for c in mine for g in c.graders})
        table.add_row(
            AREAS[cat.area], cat.id, str(len(mine)), ", ".join(graders),
            "yes" if any(c.uses_judge for c in mine) else "-",
        )
    console.print(table)

    if detail:
        for cat in cats:
            if cat.id not in keep:
                continue
            console.print(f"\n[bold]{cat.id}[/] - {cat.description or cat.title}")
            for c in (x for x in cat.cases if x in cases):
                flags = " ".join(filter(None, [
                    f"[{c.difficulty}]",
                    "agentic" if c.is_agentic else "",
                    "judge" if c.uses_judge else "",
                ]))
                console.print(f"  · [green]{c.id}[/] {c.title} [dim]{flags}[/]")


@app.command()
def scaffolds() -> None:
    """List the ways a model can be given the task."""
    from .scaffolds import available as available_scaffolds

    table = Table(title="Scaffolds")
    table.add_column("Name", style="bold")
    table.add_column("What the model gets")
    table.add_column("Measures")
    described = {
        "blind": ("one completion, no tools, no feedback",
                  "what the model produces first try"),
        "tools": ("a scratch workspace it can run Python in, plus read-only SQL",
                  "the same task with a feedback loop, closer to deployment"),
    }
    for name in available_scaffolds():
        gets, measures = described.get(name, ("-", "-"))
        table.add_row(name, gets, measures)
    console.print(table)
    console.print("[dim]The interesting number is the delta for one model: "
                  "`craftbench leaderboard` reports it.[/]")


@app.command()
def graders() -> None:
    """List the grader types a case can use."""
    from .graders import available

    console.print("Available graders: " + ", ".join(f"[bold]{g}[/]" for g in available()))
    console.print("[dim]Docs: docs/GRADERS.md[/]")


# ----------------------------------------------------------------------- run


def _run_impl(
    *, model: str, area, category, case, tag, difficulty, limit, repeat, concurrency,
    judge_model, no_judge, temperature, max_tokens, no_cache, sandbox, max_cost, tags,
    notes, save: bool, quiet: bool = False, scaffold: str = "blind",
    max_tool_steps: int = 6,
):
    from .runner import RunConfig, run_suite
    from .store import save_run

    cases = select_cases(
        all_cases(), areas=area, categories=category, ids=case, tags=tag,
        difficulty=difficulty, limit=limit,
    )
    if not cases:
        console.print("[red]No cases matched that selection.[/]")
        raise typer.Exit(2)

    selector = ", ".join(filter(None, [
        f"area={','.join(area)}" if area else "",
        f"category={','.join(category)}" if category else "",
        f"case={','.join(case)}" if case else "",
        f"tag={','.join(tag)}" if tag else "",
        f"limit={limit}" if limit else "",
    ])) or "all"

    cfg = RunConfig(
        model=model,
        scaffold=scaffold,
        max_tool_steps=max_tool_steps,
        judge_model=judge_model or os.environ.get("CRAFTBENCH_JUDGE_MODEL"),
        judge_enabled=not no_judge,
        temperature=temperature,
        max_tokens=max_tokens,
        repeat=repeat,
        concurrency=concurrency,
        use_cache=not no_cache,
        sandbox=sandbox,
        max_cost_usd=max_cost,
        tags=list(tags or []),
        notes=notes,
        selector=selector,
    )

    total = len(cases) * repeat
    if quiet:
        meta, results = run_suite(cases, cfg)
    else:
        with Progress(
            TextColumn("[progress.description]{task.description}"),
            BarColumn(), TextColumn("{task.completed}/{task.total}"), TimeElapsedColumn(),
            console=console,
        ) as progress:
            task = progress.add_task(f"[cyan]{model} [dim]({scaffold})[/]", total=total)

            def tick(res):
                mark = "[green]pass[/]" if res.passed else "[red]FAIL[/]"
                progress.console.print(f"  {mark} {res.case_id} [dim]{res.score:.2f}[/]")
                progress.advance(task)

            meta, results = run_suite(cases, cfg, on_result=tick)

    if save:
        save_run(meta, results)
    return meta, results


@app.command()
def run(
    model: str = typer.Option(..., "--model", "-m", help="Any LiteLLM model string, e.g. anthropic/claude-opus-5. Use mock:reference for a free dry run."),
    scaffold: str = typer.Option("blind", "--scaffold", "-s", help="blind = one shot, no tools. tools = the model can run code and query the database before answering."),
    max_tool_steps: int = typer.Option(6, "--max-tool-steps", help="Tool turns the `tools` scaffold may spend per case."),
    area: list[str] = typer.Option(None, "--area", "-a"),
    category: list[str] = typer.Option(None, "--category", "-c"),
    case: list[str] = typer.Option(None, "--case"),
    tag: list[str] = typer.Option(None, "--tag", "-t"),
    difficulty: list[str] = typer.Option(None, "--difficulty"),
    limit: int = typer.Option(None, "--limit", help="Run only the first N matching cases."),
    repeat: int = typer.Option(1, "--repeat", "-r", help="Attempts per case, for variance."),
    concurrency: int = typer.Option(4, "--concurrency", "-j"),
    judge_model: str = typer.Option(None, "--judge-model"),
    no_judge: bool = typer.Option(False, "--no-judge", help="Skip LLM-judged graders (free, fully deterministic)."),
    temperature: float = typer.Option(0.0, "--temperature"),
    max_tokens: int = typer.Option(1600, "--max-tokens"),
    no_cache: bool = typer.Option(False, "--no-cache"),
    sandbox: str = typer.Option("subprocess", "--sandbox", help="subprocess | docker"),
    max_cost: float = typer.Option(None, "--max-cost", help="Stop the run once spend passes this many USD."),
    tags: list[str] = typer.Option(None, "--tag-run", help="Label the run, e.g. --tag-run baseline."),
    notes: str = typer.Option("", "--notes"),
    report_after: bool = typer.Option(True, "--report/--no-report"),
) -> None:
    """Run the suite (or a slice of it) against one model."""
    from .scaffolds import available as available_scaffolds

    if scaffold not in available_scaffolds():
        console.print(f"[red]Unknown scaffold {scaffold!r}; "
                      f"available: {', '.join(available_scaffolds())}[/]")
        raise typer.Exit(2)

    meta, results = _run_impl(
        scaffold=scaffold, max_tool_steps=max_tool_steps,
        model=model, area=area, category=category, case=case, tag=tag, difficulty=difficulty,
        limit=limit, repeat=repeat, concurrency=concurrency, judge_model=judge_model,
        no_judge=no_judge, temperature=temperature, max_tokens=max_tokens, no_cache=no_cache,
        sandbox=sandbox, max_cost=max_cost, tags=tags, notes=notes, save=True,
    )
    console.print(
        f"\n[bold]{meta.run_id}[/]  scaffold [bold]{meta.scaffold}[/]  "
        f"score [bold]{100 * meta.score:.1f}%[/]  "
        f"passed {meta.n_passed}/{meta.n_cases}  cost ${meta.cost_usd:.4f}  "
        f"{meta.duration_s:.0f}s"
    )
    if report_after:
        from .report import run_report

        console.print()
        console.print(run_report(meta.run_id))


@app.command()
def validate(
    area: list[str] = typer.Option(None, "--area", "-a"),
    category: list[str] = typer.Option(None, "--category", "-c"),
    case: list[str] = typer.Option(None, "--case"),
    check_null: bool = typer.Option(True, "--check-null/--no-check-null",
                                    help="Also verify empty answers fail every case."),
    concurrency: int = typer.Option(4, "--concurrency", "-j"),
    scaffold: str = typer.Option("blind", "--scaffold", "-s"),
) -> None:
    """Self-test the suite offline: reference answers must pass, empty answers must fail.

    No API keys, no cost. This is the check that says the graders measure something -
    run it after editing any case, and in CI.
    """
    ok = True
    console.print("[bold]1/2 reference answers -> expect every case to pass[/]")
    meta, results = _run_impl(
        model="mock:reference", area=area, category=category, case=case, tag=None,
        difficulty=None, limit=None, repeat=1, concurrency=concurrency, judge_model=None,
        no_judge=True, temperature=0.0, max_tokens=1600, no_cache=True, sandbox="subprocess",
        max_cost=None, tags=["validate"], notes="suite self-test", save=False,
        scaffold=scaffold,
    )
    bad = [r for r in results if not r.passed]
    if bad:
        ok = False
        console.print(f"[red]{len(bad)} case(s) whose own reference answer does not pass:[/]")
        for r in bad:
            why = r.error or "; ".join(
                f"{g.name}={g.score:.2f} ({g.reason[:160]})"
                for g in r.graders if g.score < 1.0 and not g.skipped
            )
            console.print(f"  [red]x[/] {r.case_id}: {why}")
    else:
        console.print(f"[green]ok[/] all {len(results)} reference answers pass")

    if check_null:
        console.print("\n[bold]2/2 empty answers -> expect every case to fail[/]")
        _, null_results = _run_impl(
            model="mock:null", area=area, category=category, case=case, tag=None,
            difficulty=None, limit=None, repeat=1, concurrency=concurrency, judge_model=None,
            no_judge=True, temperature=0.0, max_tokens=1600, no_cache=True,
            sandbox="subprocess", max_cost=None, tags=["validate"], notes="null baseline",
            save=False, quiet=True, scaffold=scaffold,
        )
        lenient = [r for r in null_results if r.passed]
        if lenient:
            ok = False
            console.print(f"[red]{len(lenient)} case(s) pass with an empty answer "
                          f"(grader is too lenient):[/]")
            for r in lenient:
                console.print(f"  [red]x[/] {r.case_id}")
        else:
            mean = sum(r.score for r in null_results) / max(len(null_results), 1)
            console.print(f"[green]ok[/] empty answers fail every case "
                          f"(mean score {100 * mean:.1f}%)")

    raise typer.Exit(0 if ok else 1)


# ------------------------------------------------------------------- results


@app.command()
def runs(limit: int = typer.Option(20, "--limit", "-n"), model: str = typer.Option(None)) -> None:
    """List recorded runs."""
    from .store import list_runs

    rows = list_runs(model=model, limit=limit)
    if not rows:
        console.print("No runs yet. Try [bold]craftbench run --model mock:reference[/].")
        return
    table = Table(title=f"{len(rows)} run(s)")
    # run_id must stay copy-pasteable, so never let rich truncate it.
    table.add_column("run_id", overflow="fold", no_wrap=False)
    for col in ("created", "model", "scaffold", "cases", "score", "pass", "cost"):
        table.add_column(col)
    for r in rows:
        table.add_row(
            r["run_id"], r["created_at"][:16], r["model"], r["scaffold"], str(r["n_cases"]),
            f"{100 * (r['score'] or 0):.1f}%", f"{r['n_passed']}/{r['n_cases']}",
            f"${r['cost_usd'] or 0:.4f}",
        )
    console.print(table)


@app.command()
def report(
    run_id: str = typer.Argument(None, help="Run id or prefix; defaults to the latest run."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    fmt: str = typer.Option("md", "--format", "-f", help="md | html | csv | json"),
    out: Path = typer.Option(None, "--out", "-o"),
) -> None:
    """Show what a run got right and wrong."""
    from .report import results_csv, run_report, to_html
    from .store import export_runs, get_run, latest_run_id

    run_id = run_id or latest_run_id()
    if not run_id:
        console.print("[red]No runs recorded yet.[/]")
        raise typer.Exit(2)
    meta = get_run(run_id)
    if not meta:
        console.print(f"[red]No run matching {run_id!r}.[/]")
        raise typer.Exit(2)

    if fmt == "csv":
        text = results_csv(meta["run_id"])
    elif fmt == "json":
        text = json.dumps(export_runs([meta["run_id"]]), indent=2, default=str)
    elif fmt == "html":
        text = to_html(run_report(meta["run_id"], verbose=True), title=meta["run_id"])
    else:
        text = run_report(meta["run_id"], verbose=verbose)

    if out:
        out.write_text(text, encoding="utf-8")
        console.print(f"Wrote {out}")
    elif fmt == "md":
        console.print(text)
    else:
        sys.stdout.write(text)


@app.command()
def compare(
    run_ids: list[str] = typer.Argument(..., help="Two or more run ids (or prefixes)."),
    level: str = typer.Option("category", "--level", help="category | area"),
    fmt: str = typer.Option("md", "--format", "-f", help="md | html"),
    out: Path = typer.Option(None, "--out", "-o"),
) -> None:
    """Compare runs side by side and list which cases moved."""
    from .report import compare_runs, to_html

    text = compare_runs(list(run_ids), level=level)
    if fmt == "html":
        text = to_html(text, title="comparison")
    if out:
        out.write_text(text, encoding="utf-8")
        console.print(f"Wrote {out}")
    else:
        console.print(text)


@app.command()
def leaderboard(
    select: str = typer.Option("best", "--select", help="best | latest run per model"),
    tag: str = typer.Option(None, "--tag"),
    fmt: str = typer.Option("md", "--format", "-f"),
    out: Path = typer.Option(None, "--out", "-o"),
) -> None:
    """Rank every model that has been run, with cost per 100 cases."""
    from .report import leaderboard as build, to_html

    text = build(select=select, tag=tag)
    if fmt == "html":
        text = to_html(text, title="leaderboard")
    if out:
        out.write_text(text, encoding="utf-8")
        console.print(f"Wrote {out}")
    else:
        console.print(text)


@app.command("export")
def export_cmd(
    run_ids: list[str] = typer.Argument(None, help="Run ids; omit with --all."),
    all_runs: bool = typer.Option(False, "--all"),
    out: Path = typer.Option(None, "--out", "-o", help="Defaults to results/export-<n>runs.json"),
) -> None:
    """Write runs to a portable JSON bundle."""
    from .store import export_runs, list_runs

    ids = [r["run_id"] for r in list_runs(limit=1000)] if all_runs else list(run_ids or [])
    if not ids:
        console.print("[red]Nothing to export: pass run ids or --all.[/]")
        raise typer.Exit(2)
    bundle = export_runs(ids)
    out = out or results_dir() / f"export-{len(ids)}runs.json"
    out.write_text(json.dumps(bundle, indent=2, default=str), encoding="utf-8")
    console.print(f"Exported {len(ids)} run(s) to {out}")


@app.command("import")
def import_cmd(
    path: Path = typer.Argument(..., help="A bundle written by `craftbench export`."),
    prefix: str = typer.Option("", "--prefix", help="Prepend to imported run ids to avoid clashes."),
) -> None:
    """Load runs from someone else's export into the local database."""
    from .store import import_bundle

    ids = import_bundle(json.loads(Path(path).read_text()), prefix=prefix)
    console.print(f"Imported {len(ids)} run(s): {', '.join(ids)}")


@app.command()
def delete(run_id: str = typer.Argument(...)) -> None:
    """Delete a run and its results."""
    from .store import delete_run, get_run

    meta = get_run(run_id)
    if not meta or not delete_run(meta["run_id"]):
        console.print(f"[red]No run matching {run_id!r}.[/]")
        raise typer.Exit(2)
    console.print(f"Deleted {meta['run_id']}")


# ---------------------------------------------------------------------- data


@data_app.command("build")
def data_build(force: bool = typer.Option(False, "--force", help="Regenerate the CSVs too.")) -> None:
    """Generate the local datasets (deterministic; safe to re-run)."""
    from .datasets import build_all

    made = build_all(force=force)
    for line in made:
        console.print(f"  {line}")
    console.print("[green]Datasets ready.[/]")


@data_app.command("info")
def data_info() -> None:
    """Show the dataset files and their sizes."""
    from .paths import data_dir

    table = Table(title="Local datasets")
    table.add_column("File")
    table.add_column("Size", justify="right")
    total = 0
    for p in sorted(data_dir().rglob("*")):
        if p.is_file():
            size = p.stat().st_size
            total += size
            table.add_row(str(p.relative_to(repo_root())), f"{size / 1024:.1f} KB")
    console.print(table)
    console.print(f"Total: {total / 1024:.0f} KB")


if __name__ == "__main__":
    app()
