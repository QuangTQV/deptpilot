COMPOSE = docker compose --env-file .env -f deploy/docker-compose.yml
API = cd apps/api &&

.PHONY: up down logs ps migrate seed verify-audit test eval lint typecheck imports vendor-check check

up:            ## Build and start the stack
	$(COMPOSE) up -d --build --wait

down:          ## Stop the stack (keeps volumes)
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f api

ps:
	$(COMPOSE) ps

migrate:       ## Apply database migrations inside the stack
	$(COMPOSE) run --rm migrate

seed:          ## Create synthetic demo data (needs SEED_PASSWORD in .env)
	$(COMPOSE) exec api python -m app.seed

verify-audit:  ## Recompute the audit hash chain
	$(COMPOSE) exec api python -m app.cli verify-audit-chain

# Tests use their own database on the Compose PostgreSQL (dropped and recreated).
test:
	set -a && . ./.env && set +a && cd apps/api && \
	TEST_DATABASE_URL="postgresql+asyncpg://$$POSTGRES_USER:$$POSTGRES_PASSWORD@localhost:$${POSTGRES_PORT:-5434}/deptpilot_test" \
	uv run pytest -q

# Offline evaluation (FakeProvider) on a scratch database <db>_eval; writes eval/reports/.
eval:
	set -a && . ./.env && set +a && cd apps/api && \
	DATABASE_URL="postgresql+asyncpg://$$POSTGRES_USER:$$POSTGRES_PASSWORD@localhost:$${POSTGRES_PORT:-5434}/deptpilot_eval" \
	uv run python ../../eval/run_eval.py

lint:
	$(API) uv run ruff check . && uv run ruff format --check .

typecheck:
	$(API) uv run mypy

imports:
	$(API) uv run lint-imports

vendor-check:
	python3 scripts/check_vendor_imports.py

check: lint typecheck imports vendor-check test  ## Everything CI runs
