"""Grade the paired-analysis script against the reference procedure.

The decision rule is fixed by the prompt (Shapiro-Wilk gates the choice of test,
then Benjamini-Hochberg across all twelve endpoints), so there is exactly one
correct answer set and no room to argue about methodology after the fact.
"""

from verdict import Checks, guard, load_module, require

TEST_BY_ENDPOINT = {
    "E01": "wilcoxon", "E02": "paired_t", "E03": "paired_t", "E04": "wilcoxon",
    "E05": "wilcoxon", "E06": "wilcoxon", "E07": "paired_t", "E08": "wilcoxon",
    "E09": "wilcoxon", "E10": "paired_t", "E11": "wilcoxon", "E12": "wilcoxon",
}
SIGNIFICANT_AFTER_BH = {"E03", "E07", "E09"}
N_SIGNIFICANT_UNCORRECTED = 4


def norm(value) -> str:
    return str(value).strip().lower().replace("-", "_").replace(" ", "_")


TEST_ALIASES = {
    "paired_t": {"paired_t", "t", "ttest", "t_test", "paired_t_test", "ttest_rel",
                 "paired_ttest", "student_t"},
    "wilcoxon": {"wilcoxon", "wilcoxon_signed_rank", "signed_rank",
                 "wilcoxon_signed_rank_test", "wilcoxon_test"},
}


def canon_test(value) -> str:
    v = norm(value)
    for canonical, pool in TEST_ALIASES.items():
        if v in pool:
            return canonical
    return v


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    analyse = require(solution, "analyse")

    result = analyse("trial_measurements.csv")
    if not isinstance(result, dict):
        checks.add("analyse() returns a dict", False, weight=10.0,
                   note=f"got {type(result).__name__}")
        checks.report()
        return

    tests = result.get("tests") or {}
    correct = sum(
        1 for endpoint, expected in TEST_BY_ENDPOINT.items()
        if canon_test(tests.get(endpoint)) == expected
    )
    checks.score_part(
        "per-endpoint test choice follows the Shapiro-Wilk gate",
        correct / len(TEST_BY_ENDPOINT),
        weight=5.0,
        note=f"{correct}/12 endpoints assigned the right test",
    )

    checks.add(
        "counts 4 endpoints as normal (paired t)",
        result.get("n_normal") == 4, weight=3.0,
        note=f"got {result.get('n_normal')!r}",
    )
    checks.add(
        "counts 8 endpoints as non-normal (Wilcoxon)",
        result.get("n_nonnormal") == 8, weight=2.0,
        note=f"got {result.get('n_nonnormal')!r}",
    )
    checks.add(
        f"reports {N_SIGNIFICANT_UNCORRECTED} endpoints significant before correction",
        result.get("n_significant_uncorrected") == N_SIGNIFICANT_UNCORRECTED, weight=3.0,
        note=f"got {result.get('n_significant_uncorrected')!r}",
    )

    reported = {str(e).strip().upper() for e in (result.get("significant_endpoints") or [])}
    checks.add(
        "identifies exactly the endpoints surviving Benjamini-Hochberg at q=0.05",
        reported == SIGNIFICANT_AFTER_BH, weight=8.0,
        note=f"got {sorted(reported)}, expected {sorted(SIGNIFICANT_AFTER_BH)}",
    )

    checks.report()


if __name__ == "__main__":
    with guard("ds-stats-001 checker"):
        main()
