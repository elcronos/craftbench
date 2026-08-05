"""Run model-written code without it touching the rest of the machine.

The default backend is a subprocess: cheap, no daemon required, good enough when
you are benchmarking mainstream models on tasks that have no reason to reach for
the filesystem. It is *not* a security boundary. For untrusted models or shared
machines use ``--sandbox docker``, which drops the network and confines writes to
a scratch mount.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_IMAGE = "craftbench-sandbox:latest"


@dataclass
class ExecResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_s: float

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def tail(self, n: int = 2000) -> str:
        blob = (self.stdout + ("\n" + self.stderr if self.stderr else "")).strip()
        return blob[-n:]


def _child_env(workdir: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONWARNINGS": "ignore",
        "MPLBACKEND": "Agg",
        # Deterministic timings for the performance cases, and no thread storms
        # when 8 sandboxes run concurrently.
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }


def _popen(argv: list[str], workdir: Path, timeout_s: float) -> ExecResult:
    started = time.time()
    proc = subprocess.Popen(
        argv,
        cwd=str(workdir),
        env=_child_env(workdir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        # start_new_session put the child in its own process group; kill any
        # grandchildren it spawned along with it.
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        stdout, stderr = proc.communicate()
    return ExecResult(
        returncode=proc.returncode if not timed_out else -9,
        stdout=stdout or "",
        stderr=stderr or "",
        timed_out=timed_out,
        duration_s=time.time() - started,
    )


def run_python(
    argv: list[str],
    *,
    files: dict[str, str] | None = None,
    copy_files: dict[str, Path] | None = None,
    timeout_s: float = 60.0,
    backend: str = "subprocess",
    image: str = DEFAULT_IMAGE,
    keep_dir: Path | None = None,
    workdir: Path | None = None,
) -> tuple[ExecResult, Path]:
    """Materialise a scratch directory, run ``python argv`` in it, return the result.

    ``files`` maps relative filename -> text content (the model's code).
    ``copy_files`` maps relative filename -> source path (checkers, fixtures, data).
    The scratch directory is returned so callers can copy artifacts out; it is
    deleted unless ``keep_dir`` is given.

    Pass ``workdir`` to run inside a directory the caller owns and keeps. The
    tools scaffold uses this so a model's successive ``run_python`` calls share
    one workspace and files it writes persist between them.
    """
    caller_owns_dir = workdir is not None
    workdir = Path(workdir) if workdir is not None else Path(tempfile.mkdtemp(prefix="craftbench-"))
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        for name, content in (files or {}).items():
            dest = workdir / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        for name, src in (copy_files or {}).items():
            dest = workdir / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if Path(src).is_dir():
                shutil.copytree(src, dest, dirs_exist_ok=True)
            else:
                shutil.copyfile(src, dest)

        if backend == "docker":
            cmd = [
                "docker", "run", "--rm",
                "--network", "none",
                "--memory", "2g",
                "--cpus", "2",
                "--pids-limit", "256",
                "-v", f"{workdir}:/work",
                "-w", "/work",
                image,
                "python", "-E", "-s", *argv,
            ]
            result = _popen(cmd, workdir, timeout_s + 15)
        else:
            # -E -s: ignore PYTHON* env vars and user site-packages, but keep the
            # script's own directory importable so checkers can `import solution`.
            result = _popen([sys.executable, "-E", "-s", *argv], workdir, timeout_s)

        if keep_dir:
            keep_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(workdir, keep_dir, dirs_exist_ok=True)
        return result, workdir
    finally:
        if not keep_dir and not caller_owns_dir:
            shutil.rmtree(workdir, ignore_errors=True)


def docker_available() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=10).returncode == 0
    except Exception:
        return False
