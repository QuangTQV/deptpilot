# ADR-0007: Tool runner, approvals and agent runtime

**Status:** accepted · M2

- **Who confirms.** A tool sets `confirm_by`: `requester`, or `permission:<name>`, in which case anyone with that permission *on the record's department* may confirm (checked with `authorize`). A person who may not decide gets `404`, not `403`, so approval ids do not leak.
- **Validation before confirmation.** Side-effect tools implement `prepare()`, which runs the deterministic checks and returns the exact text shown on the confirmation card. The card text is written by the system from the stored arguments, never by the model.
- **Execution** runs the tool as the *requester* (their identity and scope), with `confirmed_by` set to the confirmer. The stored payload is decrypted, its hash recomputed and compared with `hmac.compare_digest`; on mismatch the approval becomes `failed` (`hash_mismatch`) and is audited. A tool error marks the approval `failed` and is never retried automatically.
- **Idempotency.** An approval runs at most once: the `pending → approved` UPDATE is the only gate. Agent jobs likewise run once: a worker first moves the job `queued → running` with a conditional UPDATE, so a task delivered twice does nothing the second time.
- **Agent budgets.** Defaults: 6 steps, 20,000 tokens, 90 s wall clock (`Budget`). Exceeding one fails the job with the exception name as `error`.
- **Streaming.** The worker appends progress events to a Redis list (`job:<id>:events`, 1 h TTL); `GET /chat/stream` (SSE) reads it. A list (not pub/sub) lets a client that connects late still see every event.
- **Response cache** (spec 4.7) is not built: nothing in the current tasks is called twice with the same input. Listed in the README limitations.
- **`/metrics`** is public on the API port (bound to 127.0.0.1 in Compose); Prometheus scrapes it over the Compose network.
