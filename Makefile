# Inspect Chain developer commands. Owner: P2.
# Windows without make: use .\make.ps1 <target> (same targets).

PYTHON ?= python
ifeq ($(OS),Windows_NT)
  PY := .venv/Scripts/python.exe
  PYTHON := py -3.11
else
  PY := .venv/bin/python
  PYTHON := python3.11
endif

PORT ?= 8000
ARGS ?=

.PHONY: help venv install install-vision install-report dev test test-contract seed demo clean \
	web-install web-dev web-test web-build e2e verifier

help:
	@echo "make install        create .venv (Python 3.11) and install base requirements"
	@echo "make install-vision add P1 extras (torch, anomalib, opencv)"
	@echo "make install-report add P3 extras (jinja2, matplotlib, playwright)"
	@echo "make dev            run the API with reload on http://localhost:$(PORT)"
	@echo "make test           run every test (ARGS=tests/p2 to narrow)"
	@echo "make test-contract  run only the shared contract tests"
	@echo "make seed           write the seeded demo batch and bundles (P2 Task 2)"
	@echo "make demo           seed, then start the API"
	@echo "make clean          remove caches (keeps .venv and data/)"
	@echo "make web-install    install frontend packages (Node 20+)"
	@echo "make web-dev        owner console on http://localhost:5173 (needs make dev)"
	@echo "make web-test       frontend type-check + unit/component tests"
	@echo "make web-build      production build of the frontend"
	@echo "make e2e            owner flow end to end in headless Edge/Chrome"
	@echo "make verifier       rebuild verifier/index.html from verifier/src"

venv:
	$(PYTHON) -m venv .venv
	$(PY) -m pip install --upgrade pip

install: venv
	$(PY) -m pip install -r requirements.txt

install-vision:
	$(PY) -m pip install -r requirements.txt -r requirements-vision.txt

install-report:
	$(PY) -m pip install -r requirements.txt -r requirements-report.txt

dev:
	$(PY) -m uvicorn backend.app.main:app --reload --port $(PORT)

test:
	$(PY) -m pytest $(ARGS)

test-contract:
	$(PY) -m pytest tests/contract $(ARGS)

seed:
	$(PY) scripts/seed_demo.py

demo: seed dev

web-install:
	cd frontend && npm install

web-dev:
	cd frontend && npm run dev

web-test:
	cd frontend && npm run typecheck && npm test

web-build:
	cd frontend && npm run build

e2e:
	cd frontend && npm run e2e

verifier:
	$(PY) scripts/build_verifier.py

clean:
	$(PY) -c "import pathlib, shutil; [shutil.rmtree(p) for p in pathlib.Path('.').rglob('__pycache__') if '.venv' not in p.parts]; shutil.rmtree('.pytest_cache', ignore_errors=True)"
