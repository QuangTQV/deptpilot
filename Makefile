COMPOSE = docker compose --env-file .env -f deploy/docker-compose.yml
API = cd apps/api &&

.PHONY: up down logs ps migrate test lint typecheck imports vendor-check check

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

test:
	$(API) uv run pytest -q

lint:
	$(API) uv run ruff check . && uv run ruff format --check .

typecheck:
	$(API) uv run mypy

imports:
	$(API) uv run lint-imports

vendor-check:
	python3 scripts/check_vendor_imports.py

check: lint typecheck imports vendor-check test  ## Everything CI runs
