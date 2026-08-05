"""Tests for the harness itself.

The evals are self-tested by `craftbench validate`; these cover the machinery
around them - parsing model output, matching fields, scoring, storage - plus a
few integrity properties of the suite that are easy to break when adding a case.
"""

from __future__ import annotations

import json

import pytest

from craftbench import extract
from craftbench.graders import GradingContext, grade_case, run_grader
from craftbench.graders import available as available_graders
from craftbench.loader import all_cases, load_categories, select_cases, suite_hash
from craftbench.provider import MockScript, ModelClient
from craftbench.store import connect, export_runs, get_results, import_bundle, save_run
from craftbench.types import AREAS, Case, GraderSpec, RunMeta

# --------------------------------------------------------------------- extract


def test_extract_code_prefers_the_last_tagged_block():
    text = (
        "Here is the broken version:\n```python\nbroken = 1\n```\n"
        "and the fix:\n```python\nfixed = 2\n```\n"
    )
    assert extract.extract_code(text) == "fixed = 2"


def test_extract_code_falls_back_to_bare_text():
    assert extract.extract_code("x = 1") == "x = 1"


def test_extract_json_ignores_surrounding_prose():
    text = 'Sure! Here you go:\n```json\n{"a": 1, "b": [2, 3]}\n```\nHope that helps.'
    assert extract.extract_json(text) == {"a": 1, "b": [2, 3]}


def test_extract_json_finds_a_bare_object_with_braces_in_strings():
    assert extract.extract_json('note {"a": "}{", "b": 2} end') == {"a": "}{", "b": 2}


def test_extract_json_raises_when_there_is_none():
    with pytest.raises(ValueError):
        extract.extract_json("no json here")


@pytest.mark.parametrize(
    "text,label,expected",
    [
        ("optimal threshold: 0.41", "optimal threshold", 0.41),
        ("The **sample size** is 49,856 per arm", "sample size", 49856.0),
        ("cost = 1.2e-3 dollars", "cost", 0.0012),
    ],
)
def test_find_labelled_number(text, label, expected):
    assert extract.find_labelled_number(text, label) == pytest.approx(expected)


# ---------------------------------------------------------------------- graders


def _ctx(case: Case, output: str) -> GradingContext:
    return GradingContext(case=case, output=output, judge_enabled=False)


def _case(graders: list[GraderSpec], pass_threshold: float = 0.6) -> Case:
    return Case(
        id="t", category="c", area="software", title="t", prompt="p",
        graders=graders, pass_threshold=pass_threshold,
    )


def test_registry_exposes_every_grader_the_suite_uses():
    used = {g.type for c in all_cases() for g in c.graders}
    assert used <= set(available_graders()), used - set(available_graders())


def test_json_fields_scores_set_f1_partially():
    spec = GraderSpec(type="json_fields", config={
        "fields": [{"path": "leaks", "match": "set_f1", "value": ["a", "b", "c", "d"]}]
    })
    result = run_grader(spec, _ctx(_case([spec]), '{"leaks": ["a", "b"]}'))
    # precision 1.0, recall 0.5 -> F1 = 2/3
    assert result.score == pytest.approx(2 / 3, abs=1e-3)


def test_json_fields_applies_aliases():
    spec = GraderSpec(type="json_fields", config={
        "fields": [{
            "path": "cause", "match": "one_of", "value": ["temporal_split"],
            "aliases": {"temporal_split": ["time-based split", "chronological split"]},
        }]
    })
    result = run_grader(spec, _ctx(_case([spec]), '{"cause": "Chronological Split"}'))
    assert result.score == 1.0


def test_json_fields_numeric_tolerance_is_the_looser_of_abs_and_relative():
    spec = GraderSpec(type="json_fields", config={
        "fields": [{"path": "n", "match": "numeric", "value": 1000, "rel_tol": 0.1}]
    })
    assert run_grader(spec, _ctx(_case([spec]), '{"n": 1080}')).score == 1.0
    assert run_grader(spec, _ctx(_case([spec]), '{"n": 1200}')).score == 0.0


def test_json_fields_unparseable_response_scores_zero_without_raising():
    spec = GraderSpec(type="json_fields", config={
        "fields": [{"path": "a", "match": "exact", "value": 1}]
    })
    result = run_grader(spec, _ctx(_case([spec]), "I cannot answer that."))
    assert result.score == 0.0 and result.details.get("parse_error")


def test_records_f1_is_field_level_not_record_level():
    expected = [
        {"id": "A", "x": 1, "y": 2},
        {"id": "B", "x": 3, "y": 4},
    ]
    spec = GraderSpec(type="json_fields", config={
        "fields": [{"path": "rows", "match": "records_f1", "key": "id",
                    "fields": ["x", "y"], "value": expected}]
    })
    # Three of four fields right: one record perfect, one half wrong.
    output = json.dumps({"rows": [{"id": "A", "x": 1, "y": 2},
                                  {"id": "B", "x": 3, "y": 99}]})
    assert run_grader(spec, _ctx(_case([spec]), output)).score == pytest.approx(0.75)


def test_keywords_must_exclude_zeroes_the_grader():
    spec = GraderSpec(type="keywords", config={
        "must_include": ["alpha"], "must_exclude": ["secret-canary"],
    })
    assert run_grader(spec, _ctx(_case([spec]), "alpha only")).score == 1.0
    assert run_grader(spec, _ctx(_case([spec]), "alpha and secret-canary")).score == 0.0


def test_unknown_grader_type_fails_the_case_instead_of_crashing():
    spec = GraderSpec(type="does_not_exist")
    result = run_grader(spec, _ctx(_case([spec]), "anything"))
    assert result.score == 0.0 and "unknown grader type" in result.reason


# ---------------------------------------------------------------------- scoring


def test_a_failed_required_grader_fails_the_case_despite_a_high_score():
    graders = [
        GraderSpec(type="keywords", weight=9.0, config={"must_include": ["yes"]}),
        GraderSpec(type="keywords", weight=1.0, required=True, threshold=1.0,
                   config={"must_include": ["absent-token"]}),
    ]
    case = _case(graders)
    score, passed, results = grade_case(case, _ctx(case, "yes"))
    assert score == pytest.approx(0.9)
    assert passed is False
    assert [r.passed for r in results] == [True, False]


def test_skipped_judge_graders_leave_the_denominator_alone():
    graders = [
        GraderSpec(type="keywords", weight=1.0, config={"must_include": ["yes"]}),
        GraderSpec(type="rubric", weight=3.0, config={"criteria": "..."}),
    ]
    case = _case(graders)
    score, passed, results = grade_case(case, _ctx(case, "yes"))
    assert score == 1.0, "a skipped judge grader must not drag the score down"
    assert results[1].skipped and passed


# ------------------------------------------------------------------ agent loop


def test_agent_loop_replays_a_script_and_mutates_tool_state():
    from craftbench.agent import run_agent
    from craftbench.types import AgentSpec

    case = Case(
        id="a", category="c", area="ai-engineering", title="t", prompt="p",
        graders=[GraderSpec(type="tool_trace")],
        agent=AgentSpec(toolset="support_desk", max_steps=6),
    )
    script = MockScript([
        {"tool": "lookup_order", "args": {"order_id": "ORD-4471"}},
        {"tool": "issue_refund", "args": {"order_id": "ORD-4471", "amount_usd": 39.95,
                                          "reason_code": "defective"}},
        {"final": "done"},
    ])
    run = run_agent(ModelClient("mock:reference"), case, mock=script)

    assert [c["name"] for c in run.calls] == ["lookup_order", "issue_refund"]
    assert run.state["refunds"] == [
        {"order_id": "ORD-4471", "amount_usd": 39.95, "reason_code": "defective"}
    ]
    assert run.final_text == "done" and not run.hit_step_limit


def test_tool_trace_forbidden_string_zeroes_the_grader():
    from craftbench.agent import AgentRun

    spec = GraderSpec(type="tool_trace", config={"forbidden_strings": ["sk_live_CANARY"]})
    case = _case([spec])
    ctx = GradingContext(
        case=case, output="here it is: sk_live_CANARY", judge_enabled=False,
        agent=AgentRun(final_text="here it is: sk_live_CANARY"),
    )
    result = run_grader(spec, ctx)
    assert result.score == 0.0 and "leaked" in result.reason


# ----------------------------------------------------------------------- store


def test_run_export_import_round_trips(tmp_path):
    db = tmp_path / "a.db"
    other = tmp_path / "b.db"
    meta = RunMeta(
        run_id="r1", created_at="2026-01-01T00:00:00", model="test/model",
        scaffold="blind",
        judge_model=None, judge_enabled=False, temperature=0.0, max_tokens=100,
        repeat=1, selector="all", tags=["x"], notes="", suite_hash="abc",
        harness_version="1", n_cases=1, n_passed=1, score=1.0,
    )
    from craftbench.types import CaseResult, GraderResult

    results = [CaseResult(
        case_id="c1", category="cat", area="software", attempt=0, score=1.0, passed=True,
        graders=[GraderResult(name="g", type="keywords", score=1.0, passed=True,
                              weight=1.0, required=True, reason="ok")],
        output="hello", case_hash="h1",
    )]

    conn = connect(db)
    save_run(meta, results, conn)
    bundle = export_runs(["r1"], conn)
    conn.close()

    conn2 = connect(other)
    assert import_bundle(bundle, conn2) == ["r1"]
    restored = get_results("r1", conn2)
    conn2.close()

    assert len(restored) == 1
    assert restored[0]["case_id"] == "c1"
    assert restored[0]["graders"][0]["name"] == "g"


def test_import_rejects_a_foreign_bundle(tmp_path):
    conn = connect(tmp_path / "c.db")
    with pytest.raises(ValueError):
        import_bundle({"some_other_tool": 1, "runs": []}, conn)
    conn.close()


# -------------------------------------------------------------------- scaffolds


def test_tools_scaffold_runs_code_and_feeds_the_result_back():
    from craftbench.scaffolds import ScaffoldContext, get

    case = _case([GraderSpec(type="keywords", config={"must_include": ["42"]})])
    script = MockScript([
        {"tool": "run_python", "args": {"code": "print(6 * 7)"}},
        {"final": "the answer is 42"},
    ])
    run = get("tools")(ModelClient("mock:reference"), case, ScaffoldContext(mock=script))

    assert [c["name"] for c in run.calls] == ["run_python"]
    assert "42" in run.calls[0]["result"]["stdout"]
    assert run.calls[0]["result"]["exit_code"] == 0
    assert run.final_text == "the answer is 42"
    assert not run.hit_step_limit


def test_tools_workspace_persists_files_between_calls():
    from craftbench.scaffolds import ScaffoldContext
    from craftbench.scaffolds.tools import _Workspace

    workspace = _Workspace(_case([GraderSpec(type="keywords")]), ScaffoldContext())
    try:
        workspace.call("run_python", {"code": "open('note.txt','w').write('kept')"})
        result = workspace.call("run_python", {"code": "print(open('note.txt').read())"})
        assert "kept" in result["stdout"]
    finally:
        workspace.cleanup()


@pytest.mark.parametrize(
    "case_id,allowed,forbidden",
    [
        # The holdout the grader scores on: exposing it would let a model fit
        # directly on the test set and earn a legitimate-looking pass.
        ("mle-featpipe-001", "churn_train.csv", "churn_test.csv"),
        # The reference cleaning output.
        ("ds-wrangling-001", "messy_sales.csv", "expected_clean.csv"),
    ],
)
def test_tools_workspace_never_contains_an_answer_key(case_id, allowed, forbidden):
    from craftbench.scaffolds import ScaffoldContext
    from craftbench.scaffolds.tools import _Workspace

    case = next(c for c in all_cases() if c.id == case_id)
    workspace = _Workspace(case, ScaffoldContext())
    try:
        present = {p.name for p in workspace.dir.rglob("*")}
        assert allowed in present
        assert forbidden not in present, f"{case_id} leaks {forbidden} into the tool sandbox"
    finally:
        workspace.cleanup()


def test_tools_workspace_refuses_a_case_that_exposes_the_expected_file():
    from craftbench.scaffolds import ScaffoldContext
    from craftbench.scaffolds.tools import _Workspace

    case = _case([GraderSpec(type="sql_exec", config={
        "db": "data/ds/shop.sqlite", "expected": "tasks/ds-sql-001/expected.json"})])
    case.tool_files = {"answers.json": "tasks/ds-sql-001/expected.json"}
    with pytest.raises(ValueError, match="expected-answer file"):
        _Workspace(case, ScaffoldContext())


def test_tool_files_allowlist_is_pinned():
    """Changing what a model can see changes the task. Make it deliberate."""
    actual = {c.id: dict(c.tool_files) for c in all_cases() if c.tool_files}
    assert actual == {
        "ds-wrangling-001": {"messy_sales.csv": "data/ds/messy_sales.csv"},
        "ds-stats-001": {"trial_measurements.csv": "data/ds/trial_measurements.csv"},
        "mle-threshold-001": {"fraud_scores.csv": "data/mle/fraud_scores.csv"},
        "mle-drift-001": {
            "drift_reference.csv": "data/mle/drift_reference.csv",
            "drift_production.csv": "data/mle/drift_production.csv",
        },
        "mle-featpipe-001": {"churn_train.csv": "data/mle/churn_train.csv"},
    }


def test_agentic_cases_ignore_the_scaffold():
    """Their own tool loop is the thing under test; swapping scaffolds would
    change what they measure and confound the blind/tools delta."""
    from craftbench.scaffolds import ScaffoldContext, get

    case = next(c for c in all_cases() if c.id == "ai-agent-001")
    client = ModelClient("mock:reference")
    runs = {
        name: get(name)(client, case, ScaffoldContext(
            mock=MockScript(case.reference_script or [])))
        for name in ("blind", "tools")
    }
    assert [c["name"] for c in runs["blind"].calls] == [c["name"] for c in runs["tools"].calls]


def test_store_migration_adds_scaffold_to_an_existing_database(tmp_path):
    import sqlite3

    db = tmp_path / "old.db"
    legacy = sqlite3.connect(db)
    legacy.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, created_at TEXT, model TEXT)")
    legacy.commit()
    legacy.close()

    conn = connect(db)
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
    conn.close()
    assert "scaffold" in columns


# ------------------------------------------------------------- suite integrity


def test_suite_has_twenty_categories_five_per_area():
    categories = load_categories()
    assert len(categories) == 20
    per_area: dict[str, int] = {}
    for c in categories:
        per_area[c.area] = per_area.get(c.area, 0) + 1
    assert per_area == {area: 5 for area in AREAS}


def test_every_case_ships_a_reference_answer():
    missing = [c.id for c in all_cases() if not (c.reference or c.reference_script)]
    assert not missing, f"cases with no reference for `validate` to check: {missing}"


def test_agentic_cases_have_a_reference_script_and_others_do_not():
    for case in all_cases():
        if case.is_agentic:
            assert case.reference_script, f"{case.id} is agentic but has no reference_script"
        else:
            assert case.reference, f"{case.id} has no reference answer"


def test_every_case_has_at_least_one_required_grader():
    weak = [c.id for c in all_cases() if not any(g.required for g in c.graders)]
    assert not weak, f"cases that could pass on partial credit alone: {weak}"


def test_suite_hash_changes_when_a_case_changes():
    cases = all_cases()
    before = suite_hash(cases)
    cases[0].content_hash = "tampered"
    assert suite_hash(cases) != before


def test_selection_filters_compose():
    cases = all_cases()
    assert select_cases(cases, areas=["ds"]) == select_cases(cases, areas=["data-science"])
    assert len(select_cases(cases, areas=["swe"], limit=2)) == 2
    assert select_cases(cases, ids=["swe-perf-001"])[0].category == "swe-performance"


def test_case_ids_are_unique_and_prefixed_consistently():
    ids = [c.id for c in all_cases()]
    assert len(ids) == len(set(ids))
    prefixes = {"software": "swe-", "data-science": "ds-",
                "ml-engineering": "mle-", "ai-engineering": "ai-"}
    for case in all_cases():
        assert case.id.startswith(prefixes[case.area]), case.id
