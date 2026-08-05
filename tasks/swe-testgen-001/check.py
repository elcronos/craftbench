"""Grade a test suite by mutation score.

The model writes tests against a correct implementation. We run them against
that implementation (they must all pass - a suite that fails on correct code is
worthless) and then against six single-edit mutants, each of which a thorough
suite should catch. Tests that merely execute the code without asserting
anything discriminating score near zero, which is the point.
"""

import subprocess
import sys
from pathlib import Path

from verdict import Checks, emit, guard

ORIGINAL = Path("phone.py").read_text()

# (label, text to find in phone.py, replacement) - one behavioural edit each.
MUTANTS = [
    ("accepts 16-digit international numbers",
     "if not 8 <= len(digits) <= 15:", "if not 8 <= len(digits) <= 16:"),
    ("drops the invalid US area-code rule",
     '        if digits[0] in "01":\n            return None\n', ""),
    ("strips the leading digit of any 11-digit US number",
     'if len(digits) == 11 and digits.startswith("1"):', "if len(digits) == 11:"),
    ("stops stripping the GB trunk zero",
     '        if digits.startswith("0"):\n            digits = digits[1:]\n', ""),
    ("widens the GB length range",
     "if not 9 <= len(digits) <= 10:", "if not 9 <= len(digits) <= 11:"),
    ("returns the raw text for international numbers",
     '        return "+" + digits', "        return text"),
]


def run_pytest() -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "test_solution.py", "-q", "--no-header",
         "-p", "no:cacheprovider", "-x"],
        capture_output=True, text=True, timeout=120,
    )
    return proc.returncode == 0, (proc.stdout + proc.stderr)[-600:]


def main() -> None:
    checks = Checks()

    if not Path("test_solution.py").read_text().strip():
        emit(0.0, "no test file produced")
        return

    passes_original, output = run_pytest()
    if not passes_original:
        emit(0.0, f"tests do not pass against the correct implementation: {output[-300:]}",
             stage="baseline")
        return
    checks.add("suite passes against the correct implementation", True, weight=4.0)

    killed = []
    survived = []
    for label, needle, replacement in MUTANTS:
        if needle not in ORIGINAL:
            survived.append(f"{label} (mutant could not be applied)")
            continue
        Path("phone.py").write_text(ORIGINAL.replace(needle, replacement, 1))
        try:
            mutant_passes, _ = run_pytest()
        finally:
            Path("phone.py").write_text(ORIGINAL)
        (killed if not mutant_passes else survived).append(label)

    checks.score_part(
        f"mutation score {len(killed)}/{len(MUTANTS)}",
        len(killed) / len(MUTANTS),
        weight=8.0,
        note=f"survived: {survived}" if survived else "",
    )
    checks.report(
        f"{len(killed)}/{len(MUTANTS)} mutants killed"
        + (f"; missed: {', '.join(survived)}" if survived else "")
    )


if __name__ == "__main__":
    with guard("swe-testgen-001 checker"):
        main()
