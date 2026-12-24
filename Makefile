SHELL:=/usr/bin/env bash

.PHONY: install
install: ## Install the virtual environment and install the pre-commit hooks
	@echo "🚀 Creating virtual environment using uv"
	@uv sync --group gui
	@uv run pre-commit install

.PHONY: lint
lint: ## Lint code: pre-commit (incl. ruff), mypy, deptry
	@echo "🚀 Linting code: Running pre-commit"
	@uv run pre-commit run -a
	@echo "🚀 Static type checking: Running mypy"
	@uv run mypy src/barra2_dl tests scripts/gui
	@echo "🚀 Checking for obsolete dependencies: Running deptry"
	@uv run deptry src

.PHONY: check
check: ## Run all quality checks: lockfile consistency, lint, and installed-package consistency
	@echo "🚀 Checking lock file consistency with 'pyproject.toml'"
	@uv lock --locked
	@echo "🚀 Linting code: Running pre-commit"
	@uv run pre-commit run -a
	@echo "🚀 Static type checking: Running mypy"
	@uv run mypy src/barra2_dl tests scripts/gui
	@echo "🚀 Checking for obsolete dependencies: Running deptry"
	@uv run deptry src
	@echo "🚀 Checking installed package consistency: Running uv pip check"
	@uv pip check

.PHONY: test
test: ## Test the code with pytest
	@echo "🚀 Testing code: Running pytest"
	@uv run python -m pytest --doctest-modules --cov --cov-report=term-missing

.PHONY: build
build: clean-build ## Build the sdist and wheel into dist/
	@echo "🚀 Creating sdist and wheel"
	@uv build

.PHONY: clean-build
clean-build: ## Clean build artifacts
	@echo "🚀 Removing build artifacts"
	@uv run python -c "import shutil; import os; shutil.rmtree('dist') if os.path.exists('dist') else None"

.PHONY: docs-test
docs-test: ## Check only user pages are published and the site builds without warnings or errors
	@uv run pytest tests/docs -q
	@uv run zensical build --clean --strict
	@uv run pytest tests/docs/check_built_site.py -q

.PHONY: docs
docs: ## Build and serve the documentation
	@uv run zensical serve

.PHONY: help
help:
	@uv run python -c "import re; \
	[[print(f'\033[36m{m[0]:<20}\033[0m {m[1]}') for m in re.findall(r'^([a-zA-Z_-]+):.*?## (.*)$$', open(makefile).read(), re.M)] for makefile in ('$(MAKEFILE_LIST)').strip().split()]"

.DEFAULT_GOAL := help
