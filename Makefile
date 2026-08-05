.PHONY: help setup data validate test lint run leaderboard clean sandbox-image

MODEL ?= mock:reference
ARGS  ?=

help:
	@echo "make setup           install deps (uv) and build the local datasets"
	@echo "make validate        offline self-test: reference answers pass, empty answers fail"
	@echo "make test            harness unit tests"
	@echo "make run MODEL=...   run the full suite against a model"
	@echo "make leaderboard     rank every model that has been run"
	@echo "make sandbox-image   build the Docker sandbox image (optional, safer code exec)"
	@echo ""
	@echo "  e.g. make run MODEL=anthropic/claude-opus-5 ARGS='--area ds --max-cost 1'"

setup:
	uv sync --python 3.12
	uv run craftbench data build

data:
	uv run craftbench data build

validate:
	uv run craftbench validate

test:
	uv run pytest

lint:
	uv run ruff check craftbench tasks tests

run:
	uv run craftbench run --model $(MODEL) $(ARGS)

leaderboard:
	uv run craftbench leaderboard

sandbox-image:
	docker build -f Dockerfile.sandbox -t craftbench-sandbox:latest .

clean:
	rm -rf .cache results/artifacts results/*.db results/*.json results/*.html
