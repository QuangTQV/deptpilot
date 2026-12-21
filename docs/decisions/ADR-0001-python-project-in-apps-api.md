# ADR-0001: The Python project lives in `apps/api`

**Status:** accepted · M0

The spec's layout puts the backend under `apps/api/app/` with `alembic/` and `tests/` beside it, but does not say where `pyproject.toml` goes. It goes in `apps/api/`, with its own `uv.lock`, so the API image builds from that folder alone and the Next.js app (`apps/web`) keeps its own toolchain. The root `Makefile` runs commands from `apps/api`.

Celery, the worker and `beat` are not in the M0 compose file; they arrive with the agent runtime in M2, as the M0 milestone lists only api, postgres, redis and minio.
