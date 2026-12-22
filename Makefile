.PHONY: help install sync fetch-vendor fetch-vendor-force test run all import extract check export release clean-cache

CLASS ?= XNTHK3
MODE ?= values
TAG ?=

help:
	@echo "GradeFlow shortcuts:"
	@echo "  make sync               - Sync Python environment and dependencies with uv"
	@echo "  make fetch-vendor       - Download and verify pinned fzf/gum binaries"
	@echo "  make fetch-vendor-force - Re-download pinned fzf/gum binaries"
	@echo "  make install            - Sync Python env, fetch vendor binaries, symlink gradeflow"
	@echo "  make release TAG=vX.Y.Z - Validate, run tests, tag and push release"
	@echo "  make test               - Run full pytest suite"
	@echo "  make run                - Launch interactive gradeflow menu"
	@echo "  make all CLASS=... MODE=values|formula - Run full A-Z workflow"
	@echo "  make import CLASS=...   - Import score sheets for a class"
	@echo "  make extract CLASS=...  - Extract credits from output_example/"
	@echo "  make check CLASS=...    - Review unresolved anomalies"
	@echo "  make export CLASS=... MODE=values|formula - Export summary workbook"

sync:
	uv sync --dev

fetch-vendor:
	python3 scripts/fetch_vendor.py

fetch-vendor-force:
	python3 scripts/fetch_vendor.py --force

install:
	./install.sh

release:
	./scripts/release.sh "$(TAG)"

test:
	uv run pytest -v

run:
	uv run gradeflow

all:
	uv run gradeflow all $(CLASS) --mode $(MODE)

import:
	uv run gradeflow import $(CLASS)

extract:
	uv run gradeflow extract-example $(CLASS)

check:
	uv run gradeflow check $(CLASS)

export:
	uv run gradeflow export $(CLASS) --mode $(MODE)

clean-cache:
	rm -rf .pytest_cache .ruff_cache .mypy_cache __pycache__ src/gradeflow/__pycache__ tests/__pycache__
