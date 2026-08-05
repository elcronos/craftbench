"""CraftBench: local-first engineering benchmarks for LLMs."""

__version__ = "0.1.0"

# Bumped whenever grading semantics change in a way that makes older runs
# non-comparable. Stored on every run so `craftbench compare` can warn.
HARNESS_VERSION = "1"

__all__ = ["__version__", "HARNESS_VERSION"]
