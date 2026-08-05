"""Filesystem layout.

Everything is resolved relative to the repo root so the CLI works from any cwd.
``CRAFTBENCH_HOME`` overrides it, which is how the tests point the harness at a
throwaway directory.
"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


def repo_root() -> Path:
    env = os.environ.get("CRAFTBENCH_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return PACKAGE_DIR.parent


def suites_dir() -> Path:
    return repo_root() / "suites"


def data_dir() -> Path:
    return repo_root() / "data"


def tasks_dir() -> Path:
    """Per-case assets: checker scripts, buggy sources, fixtures."""
    return repo_root() / "tasks"


def results_dir() -> Path:
    """Where runs, artifacts and exports are written.

    ``CRAFTBENCH_RESULTS`` moves them out of the repo, which matters when
    CraftBench is installed as a Claude Code plugin: the install directory is
    replaced on every plugin update, and results should outlive that.
    """
    d = Path(os.environ.get("CRAFTBENCH_RESULTS") or repo_root() / "results")
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return Path(os.environ.get("CRAFTBENCH_DB") or results_dir() / "craftbench.db")


def cache_dir() -> Path:
    d = Path(os.environ.get("CRAFTBENCH_CACHE") or repo_root() / ".cache" / "responses")
    d.mkdir(parents=True, exist_ok=True)
    return d


def artifacts_dir(run_id: str) -> Path:
    d = results_dir() / "artifacts" / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def resolve(path: str | Path) -> Path:
    """Resolve a suite-relative path (``tasks/...``, ``data/...``) to an absolute one."""
    p = Path(path)
    return p if p.is_absolute() else (repo_root() / p)
