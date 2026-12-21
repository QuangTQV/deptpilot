# ADR-0008: HR module, RAG and the offline demo agent

Status: accepted (M3)

## Context

Spec sections 4.8, 4.9 and 5 leave several choices open: how chunks are cut, how conflicts
between policy documents are detected, how a leave is decided, and how the stack can be
demonstrated without a model.

## Decisions

1. **Leave rules are deterministic** (`app/modules/hr/rules.py`, `config/hr.yaml`): working
   days exclude weekends and configured holidays; each failure raises `LeaveRuleError` with a
   stable code (`notice_period`, `overlap`, `insufficient_balance`…). Pending requests count
   against the balance, so two open requests cannot overspend it. `submit` re-checks inside a
   transaction that locks the employee row.
2. **The agent never decides a leave.** `request_leave` only creates an approval that the
   requester confirms; HR approves from the dashboard API (`/hr/leaves/{id}/approve`), which
   needs `leave:approve` in the HR department and refuses self-approval.
3. **Chunking is heading-aware**: sections split on Markdown headings, then at ~400 tokens
   with 12 % overlap. Each chunk carries its heading path as `section`.
4. **Hybrid retrieval** runs both queries with the department/status/effective-date filter
   inside the SQL, then fuses ranks with RRF (k = 60). Keyword search uses `tsvector`
   (`simple` config) over accent-folded text so "phep nam" matches "phép năm".
5. **Answers must cite** `[C#]` passages that were retrieved; otherwise the fixed "not found"
   text is returned. If a cited passage belongs to a document under conflict review, the
   answer is replaced by a "being verified" notice: the system never picks a side.
6. **Conflicts are fact-based**: documents may declare `facts:` in Markdown front matter.
   Activating a document whose fact differs from an active document of the same topic puts
   both in `conflict_review` and opens a `ReviewItem` for a human. A new version of the same
   `source_key` supersedes the old one instead.
7. **Offline demo agent**: `FakeProvider.demo_agent_rule` maps a few fixed Vietnamese intents
   (leave with dates, balance, otherwise policy search) to tool calls, and turns tool results
   into a reply. It exists so `make up && make seed` gives a working demo and CI can run
   end-to-end tests without a model. It is not a model and its behaviour is not reported as
   model quality.
8. **Worker event loops**: each Celery task runs in its own `asyncio.run`, so the DB pool is
   disposed at the end of every task (`run_async`). Without this the second task in a
   process failed before claiming its job and the job stayed `queued`.
9. **Telegram** uses the Bot HTTP API through httpx (no SDK), long polling, private chats
   only; Compose runs it under the `telegram` profile.

## Consequences

- Fact-based conflict detection only catches conflicts the authors declared; free-text
  contradictions are not detected (listed as a limitation).
- The RAG evaluation uses template questions that reuse the source wording; it measures the
  pipeline, not robustness to paraphrase.
