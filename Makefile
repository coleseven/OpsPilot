.PHONY: install test lint typecheck check

install:
	python -m pip install -e ".[dev]"

test:
	python -m pytest

lint:
	python -m ruff check .
	python -m ruff format --check .

typecheck:
	python -m mypy backend simulator

check: lint typecheck test

