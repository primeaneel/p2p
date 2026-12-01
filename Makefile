.DEFAULT_GOAL := help

TEST ?=

.PHONY: help install format lint typecheck test check clean codegen

help:
	@echo "Available commands:"
	@echo "  make install                    Install locked dependencies"
	@echo "  make format                     Format all files"
	@echo "  make lint                       Check linters"
	@echo "  make typecheck                  Check types"
	@echo "  make test [TEST=<path>]         Run all or selected tests"
	@echo "  make codegen                    Generate OpenAPI spec, TypeScript types & Python client"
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

codegen:
	uv run --no-sync python -m p2p_api.codegen
	pnpm --filter web codegen

clean:
	rm -rf .pytest_cache .ruff_cache .ty_cache
