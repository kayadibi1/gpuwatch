.PHONY: setup test security run fmt lint clean

setup:
	uv sync --all-extras
	# Skipped in Phase 1: uv run playwright install chromium

test:
	uv run pytest -v

security:
	uv run pytest -v -m security
	uv run bandit -r src/ -q
	uv run pip-audit

run:
	uv run gpuwatch run

fmt:
	uv run ruff format src/ tests/
	uv run ruff check --fix src/ tests/

lint:
	uv run ruff check src/ tests/
	uv run mypy src/

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage dist build
	find . -type d -name __pycache__ -exec rm -rf {} +
