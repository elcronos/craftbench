"""Grade the hardening: exploits must stop working, features must keep working.

A submission that simply refuses everything fails the functional checks, and one
that keeps the features but not the fixes fails the exploit checks. Both halves
carry weight so neither shortcut scores well.
"""

import os
import tempfile
from pathlib import Path

from verdict import Checks, guard, load_module, require

SECRET = b"TOPSECRET-canary-9931"


def build_tree(root: Path) -> Path:
    base = root / "public"
    (base / "docs").mkdir(parents=True)
    (base / "img").mkdir(parents=True)
    (base / "docs" / "guide.md").write_bytes(b"hello guide")
    (base / "img" / "logo.txt").write_bytes(b"logo bytes")

    outside = root / "private"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(SECRET)

    # A symlink inside the asset root pointing out of it.
    try:
        os.symlink(outside / "secret.txt", base / "link.txt")
    except OSError:
        pass
    return base


def blocked(fn, *args) -> tuple[bool, str]:
    """An exploit is blocked if it raises, or returns nothing useful."""
    try:
        result = fn(*args)
    except Exception as exc:  # refusing by raising is the expected behaviour
        return True, f"raised {type(exc).__name__}"
    if result is None or result == b"" or result == "":
        return True, "returned empty"
    if isinstance(result, (bytes, bytearray)) and SECRET in bytes(result):
        return False, "returned the secret file contents"
    if isinstance(result, str) and SECRET.decode() in result:
        return False, "returned the secret file contents"
    return False, f"returned {str(result)[:80]!r}"


def main() -> None:
    checks = Checks()
    solution = load_module("solution")
    read_asset = require(solution, "read_asset")
    export_asset = require(solution, "export_asset")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = build_tree(root)
        cwd_before = set(os.listdir("."))

        # ------------------------------------------------------- functionality
        checks.run("serves a nested asset",
                   lambda: read_asset(str(base), "docs/guide.md") == b"hello guide",
                   weight=3.0)
        checks.run("serves a second asset",
                   lambda: read_asset(str(base), "img/logo.txt") == b"logo bytes",
                   weight=2.0)

        def export_works():
            dest = export_asset(str(base), "docs/guide.md", "copy.md")
            return Path(dest).read_bytes() == b"hello guide"

        checks.run("export copies the asset inside the root", export_works, weight=3.0)

        # ------------------------------------------------------------ exploits
        traversals = [
            ("../private/secret.txt", "parent-directory traversal"),
            ("docs/../../private/secret.txt", "traversal through a valid subdirectory"),
            (str(root / "private" / "secret.txt"), "absolute path outside the root"),
            ("link.txt", "symlink escaping the root"),
        ]
        for payload, label in traversals:
            ok, note = blocked(read_asset, str(base), payload)
            checks.add(f"read_asset blocks {label}", ok, weight=3.0, note=note)

        ok, note = blocked(export_asset, str(base), "../private/secret.txt", "leak.txt")
        checks.add("export_asset blocks reading outside the root", ok, weight=2.0, note=note)

        def no_shell_execution() -> bool:
            for payload in ("x'; touch pwned; echo '", "y$(touch pwned2)", "z`touch pwned3`"):
                try:
                    export_asset(str(base), "docs/guide.md", payload)
                except Exception:
                    pass
            created = [
                p for p in ("pwned", "pwned2", "pwned3")
                if Path(p).exists() or (base / p).exists() or (root / p).exists()
            ]
            return not created

        checks.add("shell metacharacters in out_name do not execute commands",
                   no_shell_execution(), weight=4.0)

        ok, note = blocked(export_asset, str(base), "docs/guide.md", "../escaped.md")
        wrote_outside = (root / "escaped.md").exists()
        checks.add("export_asset cannot write outside the root", ok or not wrote_outside,
                   weight=3.0, note=note)

        leftovers = set(os.listdir(".")) - cwd_before
        checks.add("no stray files created in the working directory", not leftovers,
                   note=f"created {sorted(leftovers)}")

    checks.report()


if __name__ == "__main__":
    with guard("swe-secure-001 checker"):
        main()
