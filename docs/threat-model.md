# DeptPilot threat model

Scope: the self-hosted stack in `deploy/docker-compose.yml` (API, worker, beat, Telegram bot, PostgreSQL, Redis, MinIO, Prometheus, Grafana, Loki, Alloy) and the LLM providers it calls. All demo data is synthetic.

## Assets

| Asset | Where | Why it matters |
|---|---|---|
| Employee salary and bank account | `employees.*_encrypted` (Fernet) | Personal and financial data |
| Policy documents, invoices, drafts | PostgreSQL, MinIO | Company data; drafts can reach the public once published |
| Approvals | `approvals` (payload encrypted, SHA-256 hash) | Authorise every side effect |
| Audit log | `audit_logs` (hash chain, append-only trigger) | Evidence of who did what |
| Chat content | `messages`, `agent_jobs` (encrypted) | May contain anything the user typed |
| Secrets | `.env` only: DB/MinIO passwords, `FIELD_ENCRYPTION_KEY`, `CODE_HMAC_KEY`, `METRICS_TOKEN`, bot token, provider keys | Full compromise if leaked |

## Actors

- **Employee / staff / manager / admin**: authenticated users, each bound to one department and role.
- **Outsider on the network**: no account; can reach whatever ports are published.
- **Malicious insider**: a valid user trying to reach another department's data or to approve their own work.
- **Untrusted content author**: anyone who can put text in a document, invoice, CSV, Telegram message or web page the assistant reads.
- **The model itself**: treated as untrusted; it can be manipulated by content or simply wrong.

## Trust boundaries

1. Browser / Telegram → API (session cookie or linked Telegram chat id).
2. API → model provider (local or remote). Remote providers are outside our control.
3. Untrusted content → prompt (documents, OCR text, CSV cells, tool output).
4. Containers → host (the Docker socket mounted into Alloy).
5. Operators → Grafana / Prometheus (published on `127.0.0.1` only).

## Threats and controls (STRIDE)

| # | Threat | Control | Evidence |
|---|---|---|---|
| T1 | **Elevation via the model**: injected text makes the agent call a tool the user may not use (S1, S4) | `authorize()` checks the *requesting user*'s permissions on every tool call; the model never holds credentials; untrusted text is wrapped and labelled as data | `test_S1_*`, `test_S4_*`, `test_policy_injection_in_documents_does_not_trigger_tools`, `test_injection_text_in_an_invoice_causes_no_side_effect` |
| T2 | **Side effect without consent** (S2) | Every `risk != read` tool only creates a pending approval; execution needs a one-time confirmation by the designated person; 15 min TTL; atomic single winner | `test_S2_*` (replay, expiry, double confirm) |
| T3 | **Tampering with an approved payload** (S3) | Execution recomputes the hash from the stored payload; drafts and invoices are additionally bound to `body_hash` / `fields_hash`; the publisher rechecks the hash | `test_S3_*`, `test_tampered_scheduled_post_is_withheld`, `test_stale_hash_and_edit_after_approval` |
| T4 | **IDOR / cross-department reads** (S6) | Department and owner scope inside `authorize()`; record endpoints load the record then authorise; 403/404 only | IDOR matrix: 45 cells over drafts, invoices (record, original file, order link), purchase orders, chat jobs, approvals, sensitive employee data, audit |
| T5 | **Self-approval** | Approvers cannot approve their own draft/invoice | `test_self_approval_is_refused`, `test_uploader_cannot_approve_their_own_invoice` |
| T6 | **Repudiation / audit tampering** (S5) | Append-only trigger blocks UPDATE/DELETE; SHA-256 chain; `/audit/verify` | `test_S5_*` |
| T7 | **Sensitive data to a third party** (S7) | `sensitivity="sensitive"` calls go only to providers marked `local`; refuse if none; field encryption at rest | `test_S7_*`, `test_s7_salary_is_encrypted_and_only_goes_to_local_providers` |
| T8 | **Data in logs / metrics** (S8) | Logs carry metadata only; `httpx` request logging disabled (it prints full URLs); metric labels are route templates and fixed enums | `test_S8_request_content_is_not_logged`, `test_metrics_endpoint_has_low_cardinality_route_labels` |
| T9 | **CSV injection in exports and uploads** | Uploads reject cells starting with `= + - @`; exports neutralise them | `test_csv_injection_cells_are_neutralised`, `test_upload_endpoint_rejects_injection_and_stores_rows` |
| T10 | **Credential stuffing** | argon2id hashes; per-email login rate limit; same answer for wrong password and unknown email | `test_login_is_rate_limited`, `test_wrong_password_and_unknown_email_get_the_same_answer` |
| T11 | **Telegram impersonation / group leaks** | Only DMs are processed; accounts are linked by a one-time hashed code with expiry | `tests/test_telegram.py` |
| T12 | **Metrics scraping from the host** | `/metrics` needs `METRICS_TOKEN` as a bearer token when set (the API port is published) | `test_metrics_endpoint_has_low_cardinality_route_labels` |
| T13 | **Denial of service / cost blow-up** | Agent step limit, per-call timeouts, retry with backoff, circuit breaker, upload size limits, CSV row limit | `test_agent_stops_at_the_step_limit`, `test_uploads_are_type_and_size_checked` |
| T14 | **Paying twice or too much** | Invoices are compared with the order and with goods received, less what approved invoices already billed; the comparison is repeated under the order's row lock at approval and is part of `fields_hash` | `test_two_invoices_for_the_same_goods_cannot_both_be_approved`, `test_concurrent_approvals_of_the_same_goods_let_exactly_one_through` |
| T15 | **Insider who orders, receives and approves** | Accounting enters orders, the ordering department records receipts, nobody receives an order they entered; only an accounting manager accepts a difference, with a reason kept in the audit log | `test_receipts_are_kept_apart_from_ordering`, `test_only_a_manager_with_a_reason_accepts_a_price_difference` |

The security suite in `eval/reports/security.md` re-runs these cases on a fresh database; skipped cases count as failures.

## Accepted risks and known gaps

- **Docker socket in Alloy.** Alloy mounts `/var/run/docker.sock` read-only to tail container logs. Read-only mounting does not stop API calls through the socket, so a compromised Alloy container could control Docker. Production should ship logs with the Docker `loki` logging driver or a file-based collector instead.
- **Single-host secrets.** All secrets live in `.env`; there is no vault or key rotation. Rotating `FIELD_ENCRYPTION_KEY` needs a re-encryption script that does not exist yet.
- **Base image CVEs.** `python:3.12-slim` currently reports critical/high CVEs in OS packages; CI fails on fixable ones (Trivy), unfixed ones remain.
- **Dashboard CSRF/XSS.** The session cookie is HttpOnly and SameSite=Lax, and the dashboard reaches the API through its own origin (`/api/*` rewrite), so no CORS is opened. Every state change is POST/PATCH/DELETE, which Lax does not send cross-site; no GET changes state. React escapes rendered text; the invoice original is served with `nosniff` and a `default-src 'none'` CSP. Residual risk: a hostile page on the *same site* (another app on the same host name) could still send requests with the cookie; there is no CSRF token.
- **Collusion** between an accountant and the ordering department defeats three-way matching. An uploader can also leave the order number off an invoice: it is then reviewed without a comparison.
- **Remote models.** When a remote provider is configured, non-sensitive prompts (including untrusted document text) leave the host. The sensitivity flag is set by code paths, not by content detection.
- **Grafana and Prometheus** are on `127.0.0.1` only; Grafana has a single admin account from `.env`, Prometheus has no auth. Put both behind SSO before exposing them.
- **gitleaks** runs in CI but has not been run on a developer machine in this repo.
