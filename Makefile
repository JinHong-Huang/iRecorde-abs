.DEFAULT_GOAL := help

HOST ?= 127.0.0.1
PORT ?= 18080
TCIPA_PORT ?= 18090
VENV := web_app/.venv
VENV_PY := $(VENV)/bin/python
VENV_PIP := $(VENV)/bin/pip
FRONTEND_DIR := web_app/frontend
TCIPA_DIR := tcipa/tcipa_web

PYTHON ?= $(shell for p in python3.11 python3.12 python3.10 /usr/bin/python3 python3; do command -v $$p >/dev/null 2>&1 && { command -v $$p; break; }; done)

.PHONY: help setup setup-backend setup-extras setup-frontend \
	dev dev-backend dev-frontend build-frontend run build-pkg \
	tcipa-setup tcipa-dev tcipa-build tcipa-build-pkg tcipa-run tcipa-test \
	run-all test test-all clean clean-all

help:
	@echo "eConEXG Web Console & TCIPA Web - macOS/Linux Makefile"
	@echo ""
	@echo "Environment:"
	@echo "  PYTHON        = $(PYTHON)"
	@echo "  eConEXG Web   = $(HOST):$(PORT)"
	@echo "  TCIPA Web     = $(HOST):$(TCIPA_PORT)"
	@echo ""
	@echo "eConEXG Web Console Targets:"
	@echo "  make setup          Install backend venv & frontend npm dependencies"
	@echo "  make setup-extras   Install optional SDK extras (bdf,lsl,usb,wifi) & pyinstaller"
	@echo "  make dev            Run FastAPI (--reload) + Vite HMR together for debugging"
	@echo "  make dev-backend    Run FastAPI backend only with --reload"
	@echo "  make dev-frontend   Run Vite frontend dev server only"
	@echo "  make build-frontend Build Vue 3 static assets into web_app/backend/static"
	@echo "  make run            Build frontend & start integrated launcher (auto-opens browser)"
	@echo "  make build-pkg      Build standalone PyInstaller bundle into dist_out/"
	@echo "  make test           Run eConEXG backend pytest & frontend vue-tsc type-check"
	@echo ""
	@echo "TCIPA Web & Joint Targets:"
	@echo "  make tcipa-setup    Install TCIPA Web frontend deps (and optional local venv)"
	@echo "  make tcipa-dev      Run TCIPA Web backend ($(TCIPA_PORT)) + Vite HMR (5174)"
	@echo "  make tcipa-build    Build TCIPA Web frontend into tcipa/tcipa_web/backend/static"
	@echo "  make tcipa-build-pkg Build standalone TCIPA Web PyInstaller bundle into dist_out/"
	@echo "  make tcipa-run      Build frontend & start standalone TCIPA Web ($(TCIPA_PORT))"
	@echo "  make tcipa-test     Run TCIPA Web pytest & vue-tsc type-check"
	@echo "  make run-all        Build & start eConEXG ($(PORT)) + TCIPA Web ($(TCIPA_PORT)) together"
	@echo "  make test-all       Run both eConEXG and TCIPA Web test suites"
	@echo ""
	@echo "Cleanup:"
	@echo "  make clean          Remove built static assets and PyInstaller output dirs"
	@echo "  make clean-all      Also remove $(VENV) and $(FRONTEND_DIR)/node_modules"

setup: setup-backend setup-frontend

setup-backend:
	@if [ ! -x "$(VENV_PY)" ]; then \
		echo "Creating venv with $(PYTHON)..."; \
		"$(PYTHON)" -m venv "$(VENV)"; \
	fi
	"$(VENV_PY)" -m pip install --upgrade pip
	"$(VENV_PIP)" install -e . -r web_app/backend/requirements.txt pytest httpx

setup-extras: setup-backend
	"$(VENV_PIP)" install -e ".[bdf,lsl,usb,wifi]" pyinstaller

setup-frontend:
	npm --prefix "$(FRONTEND_DIR)" install

dev-backend:
	@test -x "$(VENV_PY)" || { echo "Run 'make setup' first."; exit 1; }
	PYTHONPATH=.:src "$(VENV_PY)" -m uvicorn web_app.backend.main:app --reload --host "$(HOST)" --port "$(PORT)"

dev-frontend:
	@test -d "$(FRONTEND_DIR)/node_modules" || { echo "Run 'make setup' first."; exit 1; }
	npm --prefix "$(FRONTEND_DIR)" run dev

dev:
	@test -x "$(VENV_PY)" || { echo "Run 'make setup' first."; exit 1; }
	@test -d "$(FRONTEND_DIR)/node_modules" || { echo "Run 'make setup' first."; exit 1; }
	@echo "Backend API : http://$(HOST):$(PORT)"
	@echo "Frontend HMR: http://127.0.0.1:5173"
	@echo "Press Ctrl+C to stop both servers."
	@bash -c '\
		set -e; \
		PYTHONPATH=.:src "$(VENV_PY)" -m uvicorn web_app.backend.main:app --reload --host "$(HOST)" --port "$(PORT)" & \
		BACK_PID=$$!; \
		trap "kill $$BACK_PID 2>/dev/null || true; wait $$BACK_PID 2>/dev/null || true" EXIT INT TERM; \
		npm --prefix "$(FRONTEND_DIR)" run dev \
	'

build-frontend:
	npm --prefix "$(FRONTEND_DIR)" run build

run: build-frontend
	@test -x "$(VENV_PY)" || { echo "Run 'make setup' first."; exit 1; }
	PYTHONPATH=.:src "$(VENV_PY)" -m web_app.backend.launcher --host "$(HOST)" --port "$(PORT)"

build-pkg:
	@test -x "$(VENV_PY)" || { echo "Run 'make setup' first."; exit 1; }
	@"$(VENV_PY)" -c "import PyInstaller" 2>/dev/null || { echo "PyInstaller missing. Run 'make setup-extras' first."; exit 1; }
	PYTHONPATH=.:src "$(VENV_PY)" web_app/packaging/build_local.py

tcipa-setup:
	$(MAKE) -C "$(TCIPA_DIR)" setup

tcipa-dev:
	$(MAKE) -C "$(TCIPA_DIR)" HOST="$(HOST)" PORT="$(TCIPA_PORT)" dev

tcipa-build:
	$(MAKE) -C "$(TCIPA_DIR)" build-frontend

tcipa-build-pkg:
	$(MAKE) -C "$(TCIPA_DIR)" build-pkg

tcipa-run:
	$(MAKE) -C "$(TCIPA_DIR)" HOST="$(HOST)" PORT="$(TCIPA_PORT)" run

tcipa-test:
	$(MAKE) -C "$(TCIPA_DIR)" test

run-all: build-frontend tcipa-build
	@test -x "$(VENV_PY)" || { echo "Run 'make setup' first."; exit 1; }
	@echo "eConEXG Web Console : http://$(HOST):$(PORT)"
	@echo "TCIPA Web Console   : http://$(HOST):$(TCIPA_PORT)"
	@echo "Press Ctrl+C to stop both services."
	@bash -c '\
		set -e; \
		PYTHONPATH=.:src "$(VENV_PY)" -m web_app.backend.launcher --host "$(HOST)" --port "$(PORT)" & \
		ECON_PID=$$!; \
		(cd "$(TCIPA_DIR)" && "$(abspath $(VENV_PY))" -m backend.launcher --host "$(HOST)" --port "$(TCIPA_PORT)") & \
		TCIPA_PID=$$!; \
		trap "kill $$ECON_PID $$TCIPA_PID 2>/dev/null || true; wait $$ECON_PID $$TCIPA_PID 2>/dev/null || true" EXIT INT TERM; \
		wait $$ECON_PID $$TCIPA_PID \
	'

test:
	@test -x "$(VENV_PY)" || { echo "Run 'make setup' first."; exit 1; }
	"$(VENV_PY)" -m pytest tests/test_web_backend.py tests/test_bluetooth_cross_platform.py -v
	npm --prefix "$(FRONTEND_DIR)" run type-check

test-all: test tcipa-test

clean:
	rm -rf web_app/backend/static dist_out build_out
	$(MAKE) -C "$(TCIPA_DIR)" clean

clean-all: clean
	rm -rf "$(VENV)" "$(FRONTEND_DIR)/node_modules"
	$(MAKE) -C "$(TCIPA_DIR)" clean-all
