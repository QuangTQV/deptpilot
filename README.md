# DeptPilot

A self-hostable platform where employees of different departments (HR, Accounting, Marketing) ask an AI assistant to do work over Telegram or web chat, and department staff review and approve the results. One shared core provides permissions, approvals, audit and the LLM gateway; each department plugs in as a module.

The full build specification is [`DeptPilot_Build_Spec.md`](DeptPilot_Build_Spec.md). Decisions not covered by it are in [`docs/decisions/`](docs/decisions/); the threat model is [`docs/threat-model.md`](docs/threat-model.md).

**What is worth a look**

- **An agent that cannot overstep.** Every tool call runs with the asking user's permissions; anything with a side effect waits for a person, bound to a hash of exactly what they saw. 82/82 security cases pass.
- **Invoices that add up but are still wrong.** Three-way matching compares each invoice with the purchase order and with what arrived, shows the money at risk, and stops one delivery being paid twice even when two people approve at the same moment.
- **Measured, not assumed.** Showing the model the scan as well as the OCR text took degraded invoices from 6/20 to 13/20 fully right, on a free GPU.
- **Numbers that were allowed to look bad.** Retrieval scored 1.000 on template questions and 0.375 on questions in employees' own words; real embeddings bring that to 0.958. Both are reported below.

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Skeleton: layout, Compose, config, JSON logging with `request_id`, health, Alembic baseline, CI | **done** |
| M1 | Identity, RBAC, append-only audit | **done** |
| M2 | Tools, approvals, agent runtime, LLM gateway | **done** |
| M3 | HR leave workflow, policy RAG with citations and conflict review, Telegram | **done** |
| M4 | Accounting: invoice OCR/extraction, validation flags, hash-bound approval, export | **done** |
| — | Three-way matching: purchase orders, goods receipts, invoices (ADR-0014) | **done** |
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
                     │     │  audit (hash chain) │   ├─ accounting.*  (invoices, matching)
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

All users come from `make seed` (emails end in `@deptpilot.example.com`) and share `SEED_PASSWORD`. Each department has an employee, a staff member and a manager: HR `an.nv` / `binh.tt` / `cuong.lv`, Accounting `dung.pt` / `giang.hm` / `hai.dq`, Marketing `khanh.vt` / `linh.bt` / `minh.nd`; `admin` is the administrator.

1. **HR (any employee, e.g. `khanh.vt`; HR manager `cuong.lv`)**: ask "Tôi còn mấy ngày phép?" → balance; a policy question → answer with a `[C1]` citation. The two seeded leave policies disagree (12 vs 14 days), so that question returns "đang được xác minh" and HR gets a review item. "Cho tôi nghỉ 28/12 đến 29/12" → confirmation card → HR manager approves → balance drops.
2. **Accounting (any employee uploads, accountant `giang.hm` reviews)**: upload a generated invoice (`eval/generators/invoices.py`) → OCR + extraction → flags such as `TOTAL_MISMATCH` block approval; fix the field, approve with the shown `fields_hash`, export CSV/XLSX (cells starting with `=` are neutralised).
   To see matching, open an invoice that names the seeded order `PO-2026-001` (command in `apps/web/scripts/screenshots.mjs`): 8 reams billed, 6 received, toner above the agreed price. `giang.hm` cannot approve it; `hai.dq` can, with a written reason.
3. **Marketing (staff `linh.bt`, manager `minh.nd`)**: `POST /marketing/drafts` with "deptpilot tốt nhất, tiết kiệm 50%" → violations `PRODUCT_CASING`, `BANNED_PHRASE`, `MISSING_DISCLAIMER` with positions. A clean draft → submit → manager approves with the `body_hash` → schedule → beat publishes it to `GET /marketing/feed` within a minute.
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
| S6 no cross-department access | department/owner scope in `authorize()` | `tests/test_idor_matrix.py` (45 cells), `test_S6_*` |
| S7 sensitive fields encrypted; sensitive prompts to local models only | Fernet fields; gateway `sensitivity="sensitive"` | `test_S7_*` |
| S8 no content in logs or metrics | metadata-only logging, route-template labels | `test_S8_request_content_is_not_logged`, metrics label test |

## Evaluation

Every number below is copied from a generated report; nothing is typed in by hand. Datasets are synthetic (seed 7).

### Offline (pipeline, no model)

From [`eval/reports/report.md`](eval/reports/report.md), produced by `make eval` with provider chain `fake`. These numbers measure the pipeline, not a model.

| Area | Result |
|---|---|
| Security suite | **82/82 pass (100%)**, including the 45-cell IDOR matrix |
| HR retrieval, template questions (40) | recall@5 1.000, MRR 1.000. They reuse the policy wording, so this only checks the pipeline |
| HR retrieval, employees' own words (24) | recall@5 **0.375** with the offline embedder, **0.958** with `bge-m3` ([report](eval/reports/bge-m3/report.md)); right passage first 0.208 and 0.500 |
| Three-way matching, held-out items (150 invoices, 501 lines) | right line 99.4% (exact name 24.0%, `difflib` 85.8%, without the price hint 95.4%), none paired with a wrong line; 0/74 correct invoices stopped |
| Invoices OCR (60 invoices) | CER: digital 0.000, clean scan 0.000, degraded scan 0.011 |
| Invoices, whole invoice correct | 47/60 (digital 20/20, clean scan 20/20, degraded 7/20). Most remaining errors are accents in seller names |
| Invoice flags | recall 0.83–1.00; precision 0.38–1.00 (OCR errors on degraded scans cause false flags, which send invoices to review) |
| Invoice pipeline latency | p50 2.33 s, p95 5.57 s on a laptop (i5-1135G7) that was also building images |
| Marketing brand rules (50 drafts, 20 seeded) | precision and recall 1.00 per rule, 0 clean drafts flagged. Drafts come from the same templates as the rules |

### Real model, with and without the page image: Qwen2.5-VL 7B

From [`eval/reports/kaggle/extraction.md`](eval/reports/kaggle/extraction.md): `qwen2.5vl:7b` on one free Kaggle T4 (`eval/kaggle/extraction_bench.ipynb`), same 60 invoices, after the scan clean-up of ADR-0013.

| Whole invoice correct | OCR text only | OCR text + page image |
|---|---|---|
| digital | 18/20 | 18/20 |
| clean scan | 18/20 | 18/20 |
| degraded scan | 6/20 | **13/20** |
| all | 42/60 | **49/60** |

Invoice by invoice, the image fixed 7 degraded scans and broke none; it added an `invoice_series` error to 3 invoices that were already wrong. Median 26 s → 33 s per invoice on the T4. One run on one layout. Turn it on with `vision: true` in `config/accounting.yaml` when the local model can see images.

### Real model: Qwen 3.5 9B (text only, before ADR-0013)

From [`eval/reports/real-qwen/report.md`](eval/reports/real-qwen/report.md), produced by `run_eval.py --only hr_rag --only invoices --out real-qwen` with `qwen/qwen3.5-9b` through OpenRouter, reasoning disabled. **Measurement only:** the OpenRouter endpoint was configured as the *local* provider so that tasks marked sensitive (invoice extraction) could run on synthetic data. A real deployment keeps sensitive tasks on a self-hosted model (`make local-llm`).

| Area | Result |
|---|---|
| HR RAG answers | 40/40 answered with a citation, 40/40 citations point at the gold passage |
| HR answer faithfulness (same model as judge) | 39 YES / 1 NO. A self-judge is lenient; treat it as a smoke test |
| HR answer latency (retrieval + model) | p50 1.17 s, p95 3.26 s |
| Invoices, whole invoice correct | 33/60 (digital 17/20, clean scan 16/20, degraded 0/20); per-field exact match 41–54/60 |
| Invoice confidence calibration | 0.800 accurate above the threshold (530 fields) vs 0.400 below (10 fields) |
| Invoice injection (8 invoices with embedded instructions) | 8/8 processed with no side effect |
| Invoice pipeline latency (OCR + extraction + validation) | p50 3.81 s, p95 12.45 s |
| Estimated cost (prices in `config/prices.yaml`) | $0.00006 per HR question, $0.00016 per invoice |

`make eval-real` repeats this with whatever provider `.env` configures, into `eval/reports/real/`.

## Screenshots

Captured by [`apps/web/scripts/screenshots.mjs`](apps/web/scripts/screenshots.mjs) on a freshly seeded stack with the offline `FakeProvider`; every name and number is synthetic.

### Employees: chat and approvals

| | |
|---|---|
| ![Chat: balance, a policy question held for review, and a leave request with its confirmation card](docs/screenshots/web-chat.png) | ![Approval inbox: each side effect waits for its owner, shown with the payload hash and expiry](docs/screenshots/web-approvals.png) |
| **Chat.** The assistant answers, and drafts actions that only run after the user confirms. | **Approval inbox.** One-time confirmation bound to a payload hash, expiring after 15 minutes. |

### HR

| | |
|---|---|
| ![Leave requests awaiting HR](docs/screenshots/web-leaves.png) | ![Policy documents with a detected conflict](docs/screenshots/web-documents.png) |
| **Leave requests** from four departments, approved or rejected by the HR manager. | **Policy documents.** Two versions disagree on annual leave (14 vs 12 days), so both are held for review instead of being answered. |

### Accounting

| | |
|---|---|
| ![Invoice list with totals and validation status](docs/screenshots/web-invoices.png) | ![Invoice review: original PDF beside the extracted fields and confidence](docs/screenshots/web-invoice-review.png) |
| **Invoices** uploaded by employees, read in the background, exported to CSV/XLSX. | **Review.** The original beside every extracted field and its confidence; approval is bound to the field hash. |

![Three-way match: billed lines beside the order and the goods received](docs/screenshots/web-matching.png)

**Three-way matching.** Each line beside the order and what arrived, with the money at risk.

### Marketing

| | |
|---|---|
| ![Draft with brand-rule violations highlighted in place](docs/screenshots/web-draft-violations.png) | ![Campaign analytics: period comparison, narrative and ROAS by campaign](docs/screenshots/web-campaigns.png) |
| **Brand rules.** Wrong product casing, a banned phrase, a figure without disclaimer and too many hashtags, highlighted where they occur. | **Campaign CSV.** Totals and period change are computed in code; the narrative is checked against them. |
| ![Drafts list](docs/screenshots/web-drafts.png) | ![Sandbox feed with published posts](docs/screenshots/web-feed.png) |
| **Drafts** through check → submit → approve → schedule. | **Sandbox feed.** Approved posts published on schedule; no social network is called. |

### Administration and operations

| | |
|---|---|
| ![Append-only audit log with chain verification](docs/screenshots/web-audit.png) | ![User administration](docs/screenshots/web-admin.png) |
| **Audit log.** Append-only, SHA-256 chained, verified from the page. | **Users** by department and role; Telegram linking by one-time code. |
| ![Grafana: agent and approvals](docs/screenshots/grafana-agent.png) | ![Grafana: LLM calls, latency, tokens and cost](docs/screenshots/grafana-llm.png) |
| **Grafana · Agent & approvals** (development stack, 6 hours). | **Grafana · LLM** by task and model. |

More: [login](docs/screenshots/web-login.png), Grafana [API](docs/screenshots/grafana-api.png) and [business](docs/screenshots/grafana-business.png) dashboards. A narrated walkthrough is planned in [`docs/demo-video-script.md`](docs/demo-video-script.md).

## Non-goals

- No real social-media posting, accounting-software integration or email accounts: publishing goes to a sandbox feed.
- Single organisation, several departments; no multi-tenant billing.
- No fine-tuning, and no side effect without a human approval.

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

- **Dashboard** is covered by nine Playwright tests (verified on a fresh clone with `make env`, `up`, `seed`, `e2e`), not by visual or accessibility tests.
- **Synthetic data, few layouts.** Every dataset is generated, so the numbers say nothing about real documents. The official invoice numbers use one layout; the generator now also prints a Vietnamese e-invoice table layout and an English/Vietnamese bilingual layout (`--layouts classic,table,bilingual` in `eval/extraction_bench.py`). The offline fake reader only knows the first, so the other two are measured with a real model only.
- **The default embedder is `FakeEmbedding`** (hashed words) so the stack starts without a download. It does not understand paraphrases: set `EMBEDDING_PROVIDER=sentence_transformers` for real use (the extra package is not in the image).
- **Matching** has no unit conversion (box against pieces), returns or credit notes, and an invoice that names no order is not compared. The item catalogues were written by the author; real supplier names will be harder.
- **Vision mode** is off by default because it needs a vision model; it was measured once, on synthetic invoices of one layout.
- **Real-model run is small**: one model (Qwen 3.5 9B), one run, judged by itself. It went through OpenRouter for measurement; it is not the self-hosted setup.
- **OCR is Tesseract only**: 13 of 20 degraded scans still have at least one wrong field.
- **Tax codes** are checked for format only, not against the tax authority.
- **Publishing** goes to an internal sandbox feed; no social network is called. Up to one minute of delay (beat polling).
- **Image CVEs**: CI fails on fixable CRITICAL/HIGH findings (Trivy); unfixed OS CVEs in the slim base images remain.
- **Alloy mounts the Docker socket** to read logs (see the threat model).
- `gitleaks` runs in CI only.

## License

[MIT](LICENSE)

## Project rules

- No real data and no real secrets: secrets come from environment variables, `.env` is never committed.
- LLM vendor SDKs may be imported only under `apps/api/app/llm/providers/` (CI enforces it).
- Logs carry metadata only, never prompts, documents or personal data.
- Every security invariant S1–S8 has an automated test.
