# DeptPilot

A self-hostable platform where employees of different departments (HR, Accounting, Marketing) ask an AI assistant to do work over Telegram or web chat, and department staff review and approve the results. One shared core provides permissions, approvals, audit and the LLM gateway; each department plugs in as a module.

The full build specification is [`DeptPilot_Build_Spec.md`](DeptPilot_Build_Spec.md). Decisions not covered by it are in [`docs/decisions/`](docs/decisions/); the threat model is [`docs/threat-model.md`](docs/threat-model.md).

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Skeleton: layout, Compose, config, JSON logging with `request_id`, health, Alembic baseline, CI | **done** |
| M1 | Identity, RBAC, append-only audit | **done** |
| M2 | Tools, approvals, agent runtime, LLM gateway | **done** |
| M3 | HR leave workflow, policy RAG with citations and conflict review, Telegram | **done** |
| M4 | Accounting: invoice OCR/extraction, validation flags, hash-bound approval, export | **done** |
| M5 | Marketing: brand rules, draft → approve → schedule → sandbox feed, campaign CSV analytics | **done** |
| M6 | Prometheus metrics, Grafana dashboards and alerts, Loki logs, security eval, threat model | **done** (see limitations) |
| — | Next.js dashboard (spec 4.11), Playwright smoke, CI (web, eval, Trivy, e2e) | **done** |

## Architecture

```
 Telegram (DM only) ─┐                         ┌─ local model (sensitive data)
 Next.js dashboard ──┤
 Web chat / API ─────┼─► FastAPI ─► Celery ─► agent loop ─► LLM gateway ─┤
                     │     │  authorize()        │  ToolRunner           └─ remote model (optional)
                     │     │  approvals          │   ├─ hr.*          (leave, policy RAG)
                     │     │  audit (hash chain) │   ├─ accounting.*  (invoices)
                     │     ▼                     │   └─ marketing.*   (drafts, CSV)
                     │  PostgreSQL + pgvector ◄──┘
                     │  Redis (queue, sessions) · MinIO (files) · beat (scheduled publish)
                     └─ Prometheus ◄ /metrics · Alloy ► Loki · Grafana (dashboards, alerts)
```

- **Every tool call** goes through `ToolRunner`: schema validation → `authorize()` with the *requesting user's* permissions → read tools run; side-effect tools create a **pending approval** bound to the payload hash.
- **Approvals** are confirmed once by the designated person (`/approvals/{id}/approve`, or a Telegram button), expire after 15 minutes, and re-check the hash before executing.
- **Modules** (`app/modules/<name>/`) own their models, tools, router and config; import-linter keeps them away from vendor SDKs.
- **Untrusted content** (documents, OCR text, CSV cells, tool output) is wrapped as data before it reaches a model.

More detail: [`docs/architecture.md`](docs/architecture.md).

## Quickstart (offline, no model needed)

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
make env                  # .env from .env.example with random secrets (or copy it and edit)
make up                   # app, dashboard, workers, datastores and the observability stack
make seed                 # synthetic users, HR records, policies, expense limits, brand guide
make eval                 # regenerates eval/reports/report.md
make e2e                  # Playwright smoke against the running stack
```

| URL | What |
|---|---|
| http://127.0.0.1:3002 | Dashboard (log in with a seeded account and `SEED_PASSWORD`) |
| http://127.0.0.1:8090/docs | API (OpenAPI) |
| http://127.0.0.1:3001 | Grafana (`admin` / `GRAFANA_ADMIN_PASSWORD`), folder *DeptPilot* |
| http://127.0.0.1:9092 | Prometheus |
| http://127.0.0.1:9011 | MinIO console |

Without a model configured the stack uses `FakeProvider`, a deterministic stand-in (ADR-0008). To use a real model set `LLM_PROVIDER_CHAIN` and the `LOCAL_LLM_*` / `REMOTE_LLM_*` variables; `make local-llm` starts an optional Ollama container (Compose profile `local-llm`), and `make eval-real` measures the configured model into `eval/reports/real/`. Telegram: set `TELEGRAM_BOT_TOKEN`, then add `--profile telegram` to the Compose command.

## Demo script

All users come from `make seed` and share `SEED_PASSWORD`.

1. **HR (employee `khanh.vt@…`)**: ask "Tôi còn mấy ngày phép?" → balance; a policy question → answer with a `[C1]` citation. The two seeded leave policies disagree (12 vs 14 days), so that question returns "đang được xác minh" and HR gets a review item. "Cho tôi nghỉ 28/12 đến 29/12" → confirmation card → HR manager approves → balance drops.
2. **Accounting**: upload a generated invoice (`eval/generators/invoices.py`) → OCR + extraction → flags such as `TOTAL_MISMATCH` block approval; fix the field, approve with the shown `fields_hash`, export CSV/XLSX (cells starting with `=` are neutralised).
3. **Marketing (staff `linh.bt@…`, manager `minh.nd@…`)**: `POST /marketing/drafts` with "deptpilot tốt nhất, tiết kiệm 50%" → violations `PRODUCT_CASING`, `BANNED_PHRASE`, `MISSING_DISCLAIMER` with positions. A clean draft → submit → manager approves with the `body_hash` → schedule → beat publishes it to `GET /marketing/feed` within a minute.
4. **Security**: an HR user opening a marketing draft or an invoice gets 403/404; `GET /audit/verify` reports the chain intact.
5. **Observability**: Grafana → *DeptPilot · Agent & approvals* shows tool calls and pending approvals; Explore → Loki → `{service="api"} |= "<request id>"` shows every line of one request.

## Security invariants and their tests

| Invariant | Enforced by | Tests |
|---|---|---|
| S1 tools authorised as the requesting user, deny by default | `app/rbac/policy.py` `authorize()`, `ToolRunner` | `test_S1_*`, IDOR matrix |
| S2 side effects only after a one-time, hash-bound confirmation | `app/tools/approvals.py` | `test_S2_*`, self-approval tests |
| S3 confirmed payload cannot change | hash recomputed at execution; `body_hash` / `fields_hash` | `test_S3_*`, `test_tampered_scheduled_post_is_withheld` |
| S4 untrusted content is data, never instructions | `app/agent/untrusted.py`; tools still gated by S1/S2 | `test_S4_*`, invoice / policy / CSV injection tests |
| S5 append-only audit with `request_id` | DB trigger + SHA-256 chain | `test_S5_*` |
| S6 no cross-department access | department/owner scope in `authorize()` | `tests/test_idor_matrix.py` (30 cells), `test_S6_*` |
| S7 sensitive fields encrypted; sensitive prompts to local models only | Fernet fields; gateway `sensitivity="sensitive"` | `test_S7_*` |
| S8 no content in logs or metrics | metadata-only logging, route-template labels | `test_S8_request_content_is_not_logged`, metrics label test |

## Evaluation

Every number below is copied from [`eval/reports/report.md`](eval/reports/report.md), produced by `make eval` (seed 7, provider chain `fake`). Offline numbers measure the pipeline, not a model.

| Area | Result |
|---|---|
| Security suite | **63/63 pass (100%)**, including the 30-cell IDOR matrix |
| HR RAG (40 questions, 12 docs incl. 6 distractors) | recall@5 1.000, MRR 1.000, 40/40 answered with a citation to the gold passage. An easy, template-generated set |
| Invoices OCR (60 invoices) | CER: digital 0.000, clean scan 0.001, degraded scan 0.060 |
| Invoices, whole invoice correct | 36/60 (per-field exact match 41–51/60); fields above the confidence threshold are 0.802 accurate vs 0.320 below |
| Invoice flags | recall 1.00 for most flags, 0.67 for duplicates and line-sum; precision 0.33–1.00 (degraded scans cause false flags) |
| Invoice pipeline latency | p50 0.96 s, p95 1.53 s |
| Marketing brand rules (50 drafts, 20 seeded) | precision and recall 1.00 per rule, 0 clean drafts flagged. Drafts come from the same templates as the rules |

Model quality, latency and cost with a real provider have **not** been measured yet.

## Development

```bash
cd apps/api && uv sync
make check    # ruff, mypy, import-linter, vendor-SDK boundary, pytest, dashboard lint/types/build
```

| Command | What it does |
|---|---|
| `make up` / `make down` | Start / stop the stack |
| `make logs` | Follow API logs (JSON, one line per event) |
| `make migrate` | Apply Alembic migrations |
| `make test` | Run the test suite |
| `make eval` | Regenerate the evaluation report |
| `make e2e` | Playwright smoke (invoice, HR chat, marketing) against the running stack |
| `make web-check` | Lint, type-check and build the dashboard |
| `python scripts/gen_dashboards.py` | Regenerate the provisioned Grafana dashboards |

## Known limitations

- **Dashboard** is covered by three Playwright flows, not by visual or accessibility tests.
- **Offline numbers only.** All evaluation numbers use `FakeProvider` / `FakeEmbedding`; extraction accuracy is the OCR + layout reader on one synthetic layout.
- **OCR is Tesseract only**: degraded scans get 0/20 invoices fully right; the currency was misread once in a live run.
- **Tax codes** are checked for format only, not against the tax authority.
- **Publishing** goes to an internal sandbox feed; no social network is called. Up to one minute of delay (beat polling).
- **Image CVEs**: CI fails on fixable CRITICAL/HIGH findings (Trivy); unfixed OS CVEs in the slim base images remain.
- **Alloy mounts the Docker socket** to read logs (see the threat model).
- `gitleaks` runs in CI only, and the GitHub CI run for this branch has not been checked yet.

## Project rules

- No real data and no real secrets: secrets come from environment variables, `.env` is never committed.
- LLM vendor SDKs may be imported only under `apps/api/app/llm/providers/` (CI enforces it).
- Logs carry metadata only, never prompts, documents or personal data.
- Every security invariant S1–S8 has an automated test.
