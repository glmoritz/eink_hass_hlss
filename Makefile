.PHONY: help venv run test lint preview

help:  ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-10s\033[0m %s\n", $$1, $$2}'

venv:  ## Create .venv with dev dependencies
	python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"

run:  ## Run locally (reads .env)
	PYTHONPATH=src .venv/bin/uvicorn hass_hlss.main:app --reload --host 0.0.0.0 --port 8000

test:  ## Run tests
	.venv/bin/pytest -q

lint:  ## Lint
	.venv/bin/ruff check src tests scripts

preview:  ## Render sample frames to out/ (no HA, no LLSS)
	PYTHONPATH=src .venv/bin/python scripts/preview.py out
