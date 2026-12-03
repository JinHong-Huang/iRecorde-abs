.DEFAULT_GOAL := help

HOST ?= 127.0.0.1
PORT ?= 18090
VENV := .venv
SHARED_PY := ../../web_app/.venv/bin/python
LOCAL_PY := $(VENV)/bin/python
FRONTEND_DIR := frontend

BASE_PYTHON ?= $(shell for p in python3.11 python3.12 python3.10 /usr/bin/python3 python3; do command -v $$p >/dev/null 2>&1 && { command -v $$p; break; }; done)
PYTHON ?= $(shell if [ -x "$(LOCAL_PY)" ]; then echo "$(LOCAL_PY)"; elif [ -x "$(SHARED_PY)" ]; then echo "$(SHARED_PY)"; else echo "$(BASE_PYTHON)"; fi)

.PHONY: help setup setup-backend setup-frontend \
	dev dev-backend dev-frontend build-frontend build-pkg run \
	test clean clean-all

help:
	@echo "TCIPA Web - Standalone Experiment & TriggerBox App"
	@echo ""
	@echo "Environment:"
	@echo "  PYTHON       = $(PYTHON)"
	@echo "  HOST / PORT  = $(HOST):$(PORT)"
	@echo ""
	@echo "Targets:"
	@echo "  make setup           Create local .venv (if needed) & install frontend npm deps"
	@echo "  make setup-backend   Create local .venv & install Python runtime + pytest"
	@echo "  make setup-frontend  Install frontend npm dependencies"
	@echo "  make dev             Run FastAPI (--reload, $(PORT)) + Vite HMR (5174)"
	@echo "  make dev-backend     Run FastAPI backend only with --reload"
	@echo "  make dev-frontend    Run Vite frontend dev server only"
	@echo "  make build-frontend  Type-check & build Vue SPA into backend/static"
	@echo "  make build-pkg       Build standalone PyInstaller bundle into ../../dist_out/"
	@echo "  make run             Build frontend & launch standalone server (auto-opens browser)"
	@echo "  make test            Run TCIPA Web pytest suite & frontend vue-tsc type-check"
	@echo "  make clean           Remove built backend/static assets"
	@echo "  make clean-all       Also remove $(VENV) and $(FRONTEND_DIR)/node_modules"

setup: setup-backend setup-frontend

setup-backend:
	@if [ ! -x "$(LOCAL_PY)" ]; then \
		echo "Creating venv with $(BASE_PYTHON)..."; \
		"$(BASE_PYTHON)" -m venv "$(VENV)"; \
	fi
	"$(LOCAL_PY)" -m pip install --upgrade pip
	"$(VENV)/bin/pip" install -r requirements.txt pytest httpx

setup-frontend:
	npm --prefix "$(FRONTEND_DIR)" install

dev-backend:
	"$(PYTHON)" -m uvicorn backend.main:app --reload --host "$(HOST)" --port "$(PORT)"

dev-frontend:
	@test -d "$(FRONTEND_DIR)/node_modules" || { echo "Run 'make setup-frontend' first."; exit 1; }
	npm --prefix "$(FRONTEND_DIR)" run dev

dev:
	@test -d "$(FRONTEND_DIR)/node_modules" || { echo "Run 'make setup-frontend' first."; exit 1; }
	@echo "TCIPA Backend : http://$(HOST):$(PORT)"
	@echo "TCIPA Frontend: http://127.0.0.1:5174"
	@echo "Press Ctrl+C to stop both servers."
	@bash -c '\
		set -e; \
		"$(PYTHON)" -m uvicorn backend.main:app --reload --host "$(HOST)" --port "$(PORT)" & \
		BACK_PID=$$!; \
		trap "kill $$BACK_PID 2>/dev/null || true; wait $$BACK_PID 2>/dev/null || true" EXIT INT TERM; \
		npm --prefix "$(FRONTEND_DIR)" run dev \
	'

build-frontend:
	@test -d "$(FRONTEND_DIR)/node_modules" || { echo "Run 'make setup-frontend' first."; exit 1; }
	npm --prefix "$(FRONTEND_DIR)" run build

build-pkg:
	@test -d "$(FRONTEND_DIR)/node_modules" || { echo "Run 'make setup-frontend' first."; exit 1; }
	@"$(PYTHON)" -c "import PyInstaller" 2>/dev/null || { echo "PyInstaller missing in $(PYTHON). Run 'pip install pyinstaller' or 'make setup-extras' from repo root."; exit 1; }
	"$(PYTHON)" packaging/build_local.py

run: build-frontend
	"$(PYTHON)" -m backend.launcher --host "$(HOST)" --port "$(PORT)"

test:
	"$(PYTHON)" -m pytest tests/test_tcipa_web.py -v
	npm --prefix "$(FRONTEND_DIR)" run type-check

clean:
	rm -rf backend/static

clean-all: clean
	rm -rf "$(VENV)" "$(FRONTEND_DIR)/node_modules"
