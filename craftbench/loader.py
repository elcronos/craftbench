"""Reading suite YAML into `Case` objects.

Prompts are templates over repo files so that a case never duplicates the code or
data it talks about:

* ``{{file:tasks/x/buggy.py}}``   - insert the file inside a fenced block
* ``{{raw:tasks/x/notes.md}}``    - insert verbatim
* ``{{head:data/y.csv:12}}``      - insert the first 12 lines, fenced

Every file a case depends on - prompt includes, checker scripts, fixtures - is
folded into the case's ``content_hash``. That hash travels with each result, so
`craftbench compare` can tell you when two runs are no longer comparable because
the eval itself changed.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable

import yaml

from .paths import repo_root, suites_dir
from .types import AREAS, AgentSpec, Case, Category, GraderSpec, normalise_area

_PLACEHOLDER_RE = re.compile(r"\{\{(file|raw|head):([^}:]+)(?::(\d+))?\}\}")

_SUFFIX_LANG = {
    ".py": "python",
    ".sql": "sql",
    ".csv": "csv",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".md": "markdown",
    ".txt": "text",
    ".log": "text",
    ".sh": "bash",
}


class SuiteError(Exception):
    pass


def render_prompt(text: str) -> tuple[str, list[Path]]:
    deps: list[Path] = []

    def _sub(m: re.Match[str]) -> str:
        kind, rel, arg = m.group(1), m.group(2).strip(), m.group(3)
        path = repo_root() / rel
        if not path.exists():
            raise SuiteError(f"prompt references missing file: {rel}")
        deps.append(path)
        body = path.read_text(encoding="utf-8")
        if kind == "raw":
            return body.rstrip()
        if kind == "head":
            n = int(arg or 10)
            body = "\n".join(body.splitlines()[:n])
        lang = _SUFFIX_LANG.get(path.suffix.lower(), "")
        return f"```{lang}\n{body.rstrip()}\n```"

    return _PLACEHOLDER_RE.sub(_sub, text), deps


def _grader_file_deps(config: Any) -> list[Path]:
    """Collect repo files referenced anywhere in a grader config."""
    found: list[Path] = []
    stack = [config]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, str) and node.startswith(("tasks/", "data/")):
            p = repo_root() / node
            if p.is_file():
                found.append(p)
            elif p.is_dir():
                found.extend(sorted(x for x in p.rglob("*") if x.is_file()))
    return found


def _hash_case(case_dict: dict[str, Any], deps: Iterable[Path]) -> str:
    h = hashlib.sha256()
    graded = {
        "prompt": case_dict.get("prompt", ""),
        "system": case_dict.get("system") or "",
        "version": case_dict.get("version", 1),
        "graders": case_dict.get("graders", []),
        "agent": case_dict.get("agent"),
        "tool_files": case_dict.get("tool_files"),
        "pass_threshold": case_dict.get("pass_threshold", 0.6),
    }
    h.update(json.dumps(graded, sort_keys=True, default=str).encode())
    for path in sorted(set(deps)):
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


def _parse_graders(raw: Any, case_id: str) -> list[GraderSpec]:
    if not raw:
        raise SuiteError(f"case {case_id}: needs at least one grader")
    graders = []
    for item in raw:
        if not isinstance(item, dict) or "type" not in item:
            raise SuiteError(f"case {case_id}: each grader needs a 'type'")
        graders.append(
            GraderSpec(
                type=item["type"],
                weight=float(item.get("weight", 1.0)),
                required=bool(item.get("required", False)),
                threshold=float(item.get("threshold", 1.0)),
                name=item.get("name"),
                config=item.get("config", {}) or {},
            )
        )
    return graders


def load_category(path: Path) -> Category:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("category", "area", "title", "cases"):
        if key not in raw:
            raise SuiteError(f"{path}: missing top-level key {key!r}")

    area = normalise_area(raw["area"])
    expected_dir = path.parent.name
    if expected_dir in AREAS and expected_dir != area:
        raise SuiteError(f"{path}: area {area!r} does not match directory {expected_dir!r}")

    defaults: dict[str, Any] = raw.get("defaults", {}) or {}
    cases: list[Case] = []
    for item in raw["cases"]:
        merged = {**defaults, **item}
        case_id = merged.get("id")
        if not case_id:
            raise SuiteError(f"{path}: a case is missing 'id'")

        prompt, prompt_deps = render_prompt(merged.get("prompt", ""))
        system = merged.get("system")
        if system:
            system, sys_deps = render_prompt(system)
            prompt_deps += sys_deps

        graders = _parse_graders(merged.get("graders"), case_id)
        deps = list(prompt_deps)
        for g in graders:
            deps += _grader_file_deps(g.config)

        agent_raw = merged.get("agent")
        agent = (
            AgentSpec(
                toolset=agent_raw["toolset"],
                max_steps=int(agent_raw.get("max_steps", 8)),
                state=agent_raw.get("state", {}) or {},
            )
            if agent_raw
            else None
        )

        cases.append(
            Case(
                id=case_id,
                category=raw["category"],
                area=area,
                title=merged.get("title", case_id),
                prompt=prompt,
                system=system,
                graders=graders,
                difficulty=merged.get("difficulty", "medium"),
                tags=list(merged.get("tags", []) or []),
                version=int(merged.get("version", 1)),
                max_tokens=int(merged.get("max_tokens", 1600)),
                temperature=merged.get("temperature"),
                pass_threshold=float(merged.get("pass_threshold", 0.6)),
                agent=agent,
                tool_files=dict(merged.get("tool_files") or {}),
                reference=merged.get("reference"),
                reference_script=merged.get("reference_script"),
                source_path=str(path.relative_to(repo_root())),
                content_hash=_hash_case(
                    {**merged, "prompt": prompt, "system": system, "graders": [
                        {"type": g.type, "weight": g.weight, "required": g.required,
                         "threshold": g.threshold, "config": g.config} for g in graders
                    ]},
                    deps,
                ),
            )
        )

    return Category(
        id=raw["category"],
        area=area,
        title=raw["title"],
        description=raw.get("description", ""),
        cases=cases,
        source_path=str(path.relative_to(repo_root())),
    )


def load_categories(root: Path | None = None) -> list[Category]:
    root = root or suites_dir()
    cats = [load_category(p) for p in sorted(root.rglob("*.yaml"))]
    seen_cat: set[str] = set()
    seen_case: set[str] = set()
    for c in cats:
        if c.id in seen_cat:
            raise SuiteError(f"duplicate category id {c.id!r}")
        seen_cat.add(c.id)
        for case in c.cases:
            if case.id in seen_case:
                raise SuiteError(f"duplicate case id {case.id!r}")
            seen_case.add(case.id)
    return cats


def all_cases(root: Path | None = None) -> list[Case]:
    return [case for cat in load_categories(root) for case in cat.cases]


def _split(values: Iterable[str] | None) -> set[str]:
    out: set[str] = set()
    for v in values or []:
        out |= {piece.strip() for piece in str(v).split(",") if piece.strip()}
    return out


def select_cases(
    cases: list[Case],
    *,
    areas: Iterable[str] | None = None,
    categories: Iterable[str] | None = None,
    ids: Iterable[str] | None = None,
    tags: Iterable[str] | None = None,
    difficulty: Iterable[str] | None = None,
    limit: int | None = None,
) -> list[Case]:
    area_set = {normalise_area(a) for a in _split(areas)}
    cat_set = _split(categories)
    id_set = _split(ids)
    tag_set = _split(tags)
    diff_set = _split(difficulty)

    out = []
    for c in cases:
        if area_set and c.area not in area_set:
            continue
        if cat_set and c.category not in cat_set:
            continue
        if id_set and c.id not in id_set:
            continue
        if tag_set and not (tag_set & set(c.tags)):
            continue
        if diff_set and c.difficulty not in diff_set:
            continue
        out.append(c)
    return out[:limit] if limit else out


def suite_hash(cases: list[Case]) -> str:
    h = hashlib.sha256()
    for c in sorted(cases, key=lambda x: x.id):
        h.update(f"{c.id}:{c.content_hash}".encode())
    return h.hexdigest()[:16]
