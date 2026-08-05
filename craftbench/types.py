"""Core data model.

Three nouns, borrowed from how eval suites usually end up organised:

* **case**      - one scenario: a prompt, the files it references, and the graders
                  that score the answer. Lives in a suite YAML file.
* **category**  - a group of cases testing the same skill (e.g. ``ds-sql-analytics``).
                  Exactly one YAML file per category.
* **run**       - one execution of a selection of cases against one model. Runs are
                  the unit you compare, export and import.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

AREAS: dict[str, str] = {
    "software": "Software Engineering",
    "data-science": "Data Science",
    "ml-engineering": "ML Engineering",
    "ai-engineering": "AI Engineering",
}

AREA_ALIASES: dict[str, str] = {
    "swe": "software",
    "software": "software",
    "ds": "data-science",
    "data-science": "data-science",
    "mle": "ml-engineering",
    "ml": "ml-engineering",
    "ml-engineering": "ml-engineering",
    "ai": "ai-engineering",
    "aie": "ai-engineering",
    "ai-engineering": "ai-engineering",
}


def normalise_area(value: str) -> str:
    key = value.strip().lower()
    if key not in AREA_ALIASES:
        raise ValueError(f"unknown area {value!r}; expected one of {sorted(set(AREA_ALIASES))}")
    return AREA_ALIASES[key]


@dataclass
class GraderSpec:
    """One scoring component of a case."""

    type: str
    weight: float = 1.0
    #: A required grader that scores below ``threshold`` fails the case outright,
    #: regardless of how well the other graders did.
    required: bool = False
    threshold: float = 1.0
    name: str | None = None
    config: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return self.name or self.type

    @property
    def uses_judge(self) -> bool:
        return self.type in {"rubric", "deepeval_metric"}


@dataclass
class AgentSpec:
    """Configuration for cases run through the tool-calling loop."""

    toolset: str
    max_steps: int = 8
    state: dict[str, Any] = field(default_factory=dict)


@dataclass
class Case:
    id: str
    category: str
    area: str
    title: str
    prompt: str
    graders: list[GraderSpec]
    system: str | None = None
    difficulty: str = "medium"
    tags: list[str] = field(default_factory=list)
    version: int = 1
    max_tokens: int = 1600
    temperature: float | None = None
    pass_threshold: float = 0.6
    agent: AgentSpec | None = None
    #: Inputs the `tools` scaffold may place in the model's workspace, as
    #: ``{destination_name: repo_path}``. Default-deny: a case exposes nothing
    #: unless listed here. Never put an answer key or a holdout split in this -
    #: grader fixtures are a separate list precisely because several of them are
    #: expected outputs.
    tool_files: dict[str, str] = field(default_factory=dict)
    #: Model answer used by `craftbench validate` to prove the graders work.
    reference: str | None = None
    #: Scripted tool calls a reference agent would make, for agent cases.
    reference_script: list[dict[str, Any]] | None = None
    source_path: str = ""
    #: sha256 over the graded content of the case. Changes here invalidate
    #: cross-run comparisons, so it is recorded with every result.
    content_hash: str = ""

    @property
    def is_agentic(self) -> bool:
        return self.agent is not None

    @property
    def uses_judge(self) -> bool:
        return any(g.uses_judge for g in self.graders)


@dataclass
class Category:
    id: str
    area: str
    title: str
    description: str
    cases: list[Case]
    source_path: str = ""


@dataclass
class GraderResult:
    name: str
    type: str
    score: float
    passed: bool
    weight: float
    required: bool
    reason: str = ""
    skipped: bool = False
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class CaseResult:
    case_id: str
    category: str
    area: str
    attempt: int
    score: float
    passed: bool
    graders: list[GraderResult]
    output: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False
    case_hash: str = ""
    case_version: int = 1


@dataclass
class RunMeta:
    run_id: str
    created_at: str
    model: str
    #: The scaffold the model ran under. A score belongs to the pair, so the
    #: leaderboard and comparisons key on (model, scaffold) rather than model.
    scaffold: str
    judge_model: str | None
    judge_enabled: bool
    temperature: float
    max_tokens: int
    repeat: int
    selector: str
    tags: list[str]
    notes: str
    suite_hash: str
    harness_version: str
    n_cases: int = 0
    n_passed: int = 0
    score: float = 0.0
    cost_usd: float = 0.0
    duration_s: float = 0.0
    cache_hits: int = 0
