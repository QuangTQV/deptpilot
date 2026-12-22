# DeptPilot

A self-hostable platform where employees of different departments (HR, Accounting, Marketing) ask an AI assistant to do work over Telegram or web chat, and department staff review and approve the results in a dashboard. One shared core provides permissions, approvals, audit and the LLM gateway; each department plugs in as a module.

The full build specification is [`DeptPilot_Build_Spec.md`](DeptPilot_Build_Spec.md). Decisions not covered by it are in [`docs/decisions/`](docs/decisions/).

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Skeleton: layout, Compose, config, JSON logging with `request_id`, health, Alembic baseline, CI | **done** |
| M1 | Identity, RBAC, append-only audit | **done** |
| M2 | Tools, approvals, agent runtime, LLM gateway | **done** |
| M3 | HR leave workflow, policy RAG with citations and conflict review, Telegram | **done** (dashboard pages pending) |
| M4 | Accounting: invoice OCR/extraction, validation flags, hash-bound approval, export | **done** |
| M5 | Marketing: brand rules, draft → approve → schedule → sandbox feed, campaign CSV analytics | **done** |
| M6 | Observability, security eval, threat model | in progress |

## Quickstart

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env      # then replace the change-me passwords
make up                   # api, worker, beat, migrate, postgres (pgvector), redis, minio
make seed                 # synthetic users, HR records, policy documents (needs SEED_PASSWORD)
make eval                 # offline evaluation -> eval/reports/report.md
curl localhost:8090/health/ready
```

Without a model configured the stack uses `FakeProvider`, a deterministic stand-in that
maps a few fixed intents to tools (ADR-0008). Set `LLM_PROVIDER_CHAIN` and the provider
variables in `.env` to use a real model. Telegram: set `TELEGRAM_BOT_TOKEN`, then
`docker compose --env-file .env -f deploy/docker-compose.yml --profile telegram up -d`.

`make up` waits until every service is healthy. Ports bind to `127.0.0.1` only; change them in `.env`.

## Development

```bash
cd apps/api && uv sync
make check    # ruff, mypy, import-linter, vendor-SDK boundary, pytest (same as CI)
```

| Command | What it does |
|---|---|
| `make up` / `make down` | Start / stop the stack |
| `make logs` | Follow API logs (JSON, one line per event) |
| `make migrate` | Apply Alembic migrations |
| `make test` | Run the test suite |

## Project rules

- No real data and no real secrets: secrets come from environment variables, `.env` is never committed.
- LLM vendor SDKs may be imported only under `apps/api/app/llm/providers/` (CI enforces it).
- Logs carry metadata only, never prompts, documents or personal data.
- Every security invariant S1–S8 in the spec gets an automated test.
