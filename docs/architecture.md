# Architecture

See section 3 of [`DeptPilot_Build_Spec.md`](../DeptPilot_Build_Spec.md). This file records what is actually built.

## Built so far (M0)

| Part | Where | Notes |
|---|---|---|
| FastAPI app factory | `apps/api/app/main.py` | `/health` (liveness), `/health/ready` (Postgres, Redis, MinIO) |
| Settings | `apps/api/app/core/config.py` | environment variables only |
| JSON logging + request id | `app/core/logging.py`, `app/observability/middleware.py` | ADR-0003 |
| Error body | `app/core/errors.py` | `{"error": {"code", "message", "request_id"}}` |
| Database | `app/db/`, `alembic/` | async SQLAlchemy; baseline migration enables `vector` |
| Compose | `deploy/docker-compose.yml` | api, migrate (one-shot), postgres (pgvector), redis, minio |
| Boundaries | `pyproject.toml` (import-linter), `scripts/check_vendor_imports.py` | ADR-0002 |
