set shell := ["bash", "-cu"]

# Bootstrap the project environment and install development dependencies

init:
    uv sync --group dev

# Run Ruff formatter in-place

fmt:
    uv run ruff format .

# Check lint rules and formatting without changing files

lint:
    uv run ruff check .
    uv run ruff format --check .

# Run static type checks

typecheck:
    uv run mypy src tests

# Execute test suite

test:
    uv run pytest

# Run security checks against source and dependencies

security:
    uv run bandit -q -r src
    uv run pip-audit --skip-editable

# Full local quality gate

check: lint typecheck test security

# Full local quality gate without running tests

check-no-test: lint typecheck security
