.DEFAULT_GOAL := help
UV ?= uv

.PHONY: help install sync test test-all lint format format-check typecheck check demo clean revision

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## Create the environment and install all dependency groups
	$(UV) sync --all-extras

sync: install ## Alias for install

test: ## Run the test suite (OpenAI-marked tests are deselected)
	$(UV) run pytest

test-all: ## Run every test including live OpenAI tests (requires credentials + opt-in)
	TVF_RUN_OPENAI_TESTS=1 $(UV) run pytest -m ""

lint: ## Ruff lint
	$(UV) run ruff check .

format: ## Ruff format (writes)
	$(UV) run ruff format .

format-check: ## Ruff format check (read-only)
	$(UV) run ruff format --check .

typecheck: ## mypy
	$(UV) run mypy src

check: lint format-check typecheck test ## Everything CI runs

demo: ## Run the full mock pipeline for the bundled Reform example
	$(UV) run tarih-video-factory build reform --text-provider mock --image-provider mock

revision: ## Autogenerate a new Alembic revision against a scratch database
	$(UV) run alembic revision --autogenerate -m "$(m)"
	@echo "Review the generated file, then delete .alembic-scratch.db"

# Project databases are migrated automatically when a project is opened; there is no manual
# `alembic upgrade` step in normal use. Each project has its own file at projects/<slug>/project.db.

clean: ## Remove tooling caches (does NOT touch projects/)
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml
