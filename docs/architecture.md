# Architecture

See section 3 of [`DeptPilot_Build_Spec.md`](../DeptPilot_Build_Spec.md). This file records what is actually built.

## Built (M0–M6)

| Part | Where | Notes |
|---|---|---|
| FastAPI app factory | `apps/api/app/main.py` | `/health` (liveness), `/health/ready` (Postgres, Redis, MinIO) |
| Settings | `apps/api/app/core/config.py` | environment variables only |
| JSON logging + request id | `app/core/logging.py`, `app/observability/middleware.py` | ADR-0003 |
| Error body | `app/core/errors.py` | `{"error": {"code", "message", "request_id"}}` |
| Database | `app/db/`, `alembic/` | async SQLAlchemy; baseline migration enables `vector` |
| Compose | `deploy/docker-compose.yml` | api, migrate (one-shot), postgres (pgvector), redis, minio |
| Boundaries | `pyproject.toml` (import-linter), `scripts/check_vendor_imports.py` | ADR-0002 |
| Identity, RBAC, audit | `app/auth/`, `app/rbac/policy.py`, `app/core/audit.py` | argon2id, Redis sessions, `authorize()`, hash-chained append-only audit (ADR-0005, 0006) |
| Tools, approvals, agent | `app/tools/`, `app/agent/` | ToolRunner, hash-bound approvals, Celery jobs (ADR-0007) |
| LLM gateway | `app/llm/` | provider chain per task, retries, circuit breaker, sensitive routing, FakeProvider |
| RAG | `app/rag/` | hybrid pgvector + tsvector, RRF, verified citations, conflict review (ADR-0008) |
| HR module | `app/modules/hr/` | leave balance/request/approval, policy documents |
| Accounting module | `app/modules/accounting/` | OCR (Tesseract), optional page images for a vision model, extraction, flags, approval, export (ADR-0009, 0013) |
| Three-way matching | `app/modules/accounting/matching.py`, `procurement.py`, `orders_api.py` | purchase orders, goods receipts, line pairing, over-billing checks repeated under a row lock at approval (ADR-0014) |
| Marketing module | `app/modules/marketing/` | brand rules, draft workflow, sandbox publishing, CSV analytics (ADR-0010) |
| Telegram | `app/channels/telegram.py` | DM only, `/link`, approval buttons, file intake |
| Observability | `app/observability/`, `deploy/{prometheus,grafana,loki,alloy}/` | `/metrics` (token), worker multiprocess metrics, 4 dashboards, 5 alerts, Loki with `request_id` links (ADR-0011) |
| Dashboard | `apps/web/` | Next.js App Router behind a same-origin `/api` rewrite, permission-filtered navigation, keyset-paged lists, Playwright smoke (ADR-0012) |
| Evaluation | `eval/` | HR RAG, invoices, three-way matching, marketing, security suite; `extraction_bench.py` for a borrowed GPU |
