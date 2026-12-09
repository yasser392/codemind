SHELL := /bin/bash
UV_VERSION := 0.13.13
UV := $(CURDIR)/.tools/bin/uv
PYTHON ?= python3

.PHONY: setup dev backend frontend test lint format eval

$(UV):
	$(PYTHON) -m venv .tools
	.tools/bin/pip install --quiet --disable-pip-version-check uv==$(UV_VERSION)

setup: $(UV) ## Install backend and frontend dependencies
	cd backend && $(UV) sync --locked
	cd frontend && npm ci

dev: $(UV) ## Run both servers; Ctrl+C stops them
	@trap 'kill 0' EXIT INT TERM; \
	$(MAKE) --no-print-directory backend & \
	$(MAKE) --no-print-directory frontend & \
	wait

backend: $(UV)
	cd backend && $(UV) run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir app

frontend:
	cd frontend && npm run dev

test: $(UV)
	cd backend && $(UV) run --locked pytest
	cd frontend && npm test

lint: $(UV)
	cd backend && $(UV) run --locked ruff check . && $(UV) run --locked ruff format --check .
	cd frontend && npm run lint && npm run typecheck

eval: $(UV) ## Retrieval evaluation on pinned public repositories (needs internet)
	cd backend && $(UV) run --locked python -m eval.run_eval questions
	cd backend && $(UV) run --locked python -m eval.run_eval heldout

format: $(UV)
	cd backend && $(UV) run --locked ruff check --fix . && $(UV) run --locked ruff format .
