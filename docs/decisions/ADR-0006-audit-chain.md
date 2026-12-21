# ADR-0006: Audit chain details

**Status:** accepted · M1

- `row_hash = sha256(prev_hash || canonical_row)`; the canonical row is sorted-key JSON of ts (UTC, second precision), actor, action, resource, decision, details and request_id. The first row uses 64 zeros as `prev_hash`.
- Writers take `pg_advisory_xact_lock`, so two concurrent writers cannot chain onto the same previous row.
- A statement-level trigger raises on `UPDATE`, `DELETE` and `TRUNCATE` of `audit_logs`. When a `deptpilot_app` database role exists, migration 0002 also revokes those privileges from it. Compose currently connects as the database owner (one role keeps the demo simple); splitting migration and application roles is listed as a hardening item.
- The chain is tamper-evident, not tamper-proof: someone who can insert rows can append forged ones, but `verify-audit-chain` reports the first row whose hash does not follow from its predecessor.
- The four departments (`HR`, `ACCOUNTING`, `MARKETING`, `IT`) are inserted by migration 0002, because permissions and module ownership depend on them existing.
