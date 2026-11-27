.DEFAULT_GOAL := help

TEST ?=

.PHONY: help install format lint typecheck test check clean

help:
	@echo "Available commands:"
	@echo "  make install                    Install locked dependencies"
	@echo "  make format                     Format all files"
	@echo "  make lint                       Check linters"
	@echo "  make typecheck                  Check types"
	@echo "  make test [TEST=<path>]         Run all or selected tests"
	@echo "  make clean                      Remove caches"

install:
	pnpm install --frozen-lockfile
	uv sync --locked --all-packages

format:
	pnpm exec oxfmt --write .
	uv run --all-packages ruff format .

lint:
	pnpm exec oxlint .
	uv run --all-packages ruff check .

typecheck:
	uv run --all-packages ty check

test:
	uv run --all-packages pytest $(TEST)

clean:
	rm -rf .pytest_cache .ruff_cache .ty_cache
