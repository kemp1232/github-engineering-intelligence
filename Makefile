# GitHub Engineering Intelligence: thin wrappers over the uv / pnpm / gei commands.
#
# Setup (once): Python 3.12 with uv, Node >= 22 with pnpm 11 (corepack or standalone).
#   make setup        uv sync + pnpm install
# Nothing here talks to Cloudflare: local runs use the filesystem object store
# (.local/), SQLite metadata and `wrangler dev --local`. See docs/local-development.md.

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV ?= uv
PNPM ?= pnpm
GEI := $(UV) run gei

# Local fixture pipeline (synthetic data: 2 complete weeks from 2026-11-02 + 36 hours)
FIXTURE_DIR := $(CURDIR)/.local/fixtures
FIXTURE_ENV := GEI_LOCAL_ROOT=$(FIXTURE_DIR)/store GEI_SQLITE_PATH=$(FIXTURE_DIR)/metadata.db \
	GEI_WORK_DIR=$(FIXTURE_DIR)/work GEI_DUCKDB_TEMP_DIR=$(FIXTURE_DIR)/duckdb_tmp

# Benchmark input: GH Archive files (read only). Falls back to the hand-crafted fixture.
BENCH_BRONZE ?= $(CURDIR)/data/bronze
BENCH_OUT ?= $(CURDIR)/.local/benchmark-result.json

# wrangler dev
DEV_PORT ?= 8787
DEV_STATE := $(CURDIR)/.wrangler/dev
SNAPSHOT_DIR ?= $(CURDIR)/fixtures/snapshot

.PHONY: help setup lint format test test-integration test-realdata dbt worker web e2e \
	pipeline-local dev benchmark workflows-check check-all clean-local

help: ## List targets
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

setup: ## Install Python (uv) and JS (pnpm) dependencies from the lockfiles
	$(UV) sync --frozen
	$(PNPM) install --frozen-lockfile

lint: ## Ruff lint + format check, web ESLint
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(PNPM) -C web lint

format: ## Apply ruff formatting
	$(UV) run ruff format .

test: ## Python tests (unit + integration; realdata tests skip without GEI_LEGACY_DATA_DIR)
	$(UV) run pytest -q

test-integration: ## Python integration tests only (dbt builds, publication, benchmark)
	$(UV) run pytest -q -m integration

test-realdata: ## Equivalence and Gold on the legacy local data (set GEI_LEGACY_DATA_DIR)
	@test -n "$${GEI_LEGACY_DATA_DIR:-}" || { echo "set GEI_LEGACY_DATA_DIR=<path to legacy data/>"; exit 2; }
	$(UV) run pytest -q -m realdata

dbt: ## dbt parse + full dbt build with all tests on both fixtures (temporary stores)
	@tmp="$$(mktemp -d)"; \
	GEI_DUCKDB_PATH="$$tmp/parse.duckdb" GEI_DUCKDB_TEMP_DIR="$$tmp/duck_tmp" \
		$(UV) run dbt parse --project-dir dbt --profiles-dir dbt --target-path "$$tmp/target" \
		--log-path "$$tmp/logs" --vars "$$($(GEI) gold vars)"; \
	$(GEI) export-fixture-snapshot --kind synthetic --out "$$tmp/synthetic"; \
	$(GEI) export-fixture-snapshot --kind events --out "$$tmp/events"; \
	echo "dbt fixture builds passed (outputs in $$tmp)"

worker: ## Worker typecheck + tests + deploy dry-run (no Cloudflare credentials needed)
	$(PNPM) -C worker typecheck
	$(PNPM) -C worker test
	@test -f web/dist/index.html || $(PNPM) -C web build
	$(PNPM) -C worker exec wrangler deploy --dry-run --outdir $(CURDIR)/.wrangler/dry-run

web: ## Web typecheck + lint + tests + production build
	$(PNPM) -C web typecheck
	$(PNPM) -C web lint
	$(PNPM) -C web test
	$(PNPM) -C web build

e2e: ## Playwright against wrangler dev --local seeded from fixtures/snapshot (builds web first)
	$(PNPM) -C web build
	$(PNPM) -C web e2e

pipeline-local: ## Run the real pipeline on synthetic fixture archives into .local/fixtures
	$(GEI) fixtures bronze --kind synthetic --out $(FIXTURE_DIR)/bronze
	$(FIXTURE_ENV) $(GEI) db migrate
	@# Three backfill windows (168-archive cap): the 2nd and 3rd runs are incremental.
	$(FIXTURE_ENV) $(GEI) pipeline run --mode backfill --source $(FIXTURE_DIR)/bronze \
		--start 2026-11-02T00 --end 2026-11-09T00
	$(FIXTURE_ENV) $(GEI) pipeline run --mode backfill --source $(FIXTURE_DIR)/bronze \
		--start 2026-11-09T00 --end 2026-11-16T00
	$(FIXTURE_ENV) $(GEI) pipeline run --mode backfill --source $(FIXTURE_DIR)/bronze \
		--start 2026-11-16T00 --end 2026-11-17T12
	$(FIXTURE_ENV) $(GEI) retention
	@echo "snapshot store: $(FIXTURE_DIR)/store (serve it with: make dev SNAPSHOT_DIR=$(FIXTURE_DIR)/store)"

dev: ## Build the SPA, seed local R2/D1 from SNAPSHOT_DIR, run wrangler dev --local
	@test -f web/dist/index.html || $(PNPM) -C web build
	node worker/scripts/seed-local.mjs --dir $(SNAPSHOT_DIR) --persist-to $(DEV_STATE) --prefix gold/
	$(PNPM) -C worker exec wrangler dev --local --persist-to $(DEV_STATE) --port $(DEV_PORT) \
		--var ENVIRONMENT:development

benchmark: ## Time ingest/Silver/Gold/no-op on BENCH_BRONZE (default data/bronze, else fixture)
	@if ls $(BENCH_BRONZE)/*.json.gz >/dev/null 2>&1; then \
		$(GEI) benchmark --bronze-dir $(BENCH_BRONZE) --out $(BENCH_OUT) >/dev/null; \
	else \
		echo "$(BENCH_BRONZE) has no archives; using the hand-crafted event fixture"; \
		$(GEI) fixtures bronze --kind events --out $(FIXTURE_DIR)/events-bronze; \
		GEI_BUDGETS_PATH=tests/fixtures/budgets.yml $(GEI) benchmark \
			--bronze-dir $(FIXTURE_DIR)/events-bronze --out $(BENCH_OUT) >/dev/null; \
	fi
	@echo "result: $(BENCH_OUT)"

workflows-check: ## Parse the GitHub workflow YAML (and run actionlint if installed)
	$(UV) run python -c "import sys, yaml; [yaml.safe_load(open(f)) for f in sys.argv[1:]]" .github/workflows/*.yml
	@if command -v actionlint >/dev/null; then actionlint; else echo "actionlint not installed: YAML parse only"; fi

check-all: lint test dbt worker web e2e workflows-check ## Everything CI runs (except the secrets scan)

clean-local: ## Remove local fixture pipeline state (.local/fixtures, .wrangler/dev)
	rm -rf $(FIXTURE_DIR) $(DEV_STATE)
