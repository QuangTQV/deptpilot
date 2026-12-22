# ADR-0010: Marketing module

## Context
Spec section 7 asks for brand-rule validation, a draft → submit → approve → schedule → publish workflow, and campaign CSV analytics with a model-written narrative.

## Decisions
- **Brand rules are plain Python over `config/brand.yaml`.** Each violation carries its character span, so the UI can highlight it. Banned phrases are matched accent-insensitively (`fold()` keeps positions).
- **Approval is bound to the body hash.** Submit, approve and schedule all require the `body_hash` the person saw. Any edit after submission resets the draft to `draft` and clears the approval. The publisher checks the hash again and withholds a post whose body changed in the database after approval.
- **No self-approval**: a manager cannot approve a draft they wrote.
- **Publishing is a Celery beat job every minute** (`deptpilot.publish_due_posts`) that claims due posts with a conditional `UPDATE`, instead of one ETA task per post. Rescheduling or cancelling then needs no task revocation, and a second tick cannot publish twice. Posts go only to the internal `sandbox_feed` table; no real social network is called.
- **`draft_post` saves without a confirmation card.** A private draft has no effect outside the workspace; submit/approve/schedule still need confirmation.
- **CSV parsing uses the standard library, not pandas.** The file is small (≤ 5 000 rows, 2 MB) and strict: fixed columns, typed values, ranges, and cells that start with `= + - @` are rejected (CSV injection).
- **Narrative post-check.** Every number in the model's text must appear in the computed report (with rounding/format variants); otherwise the deterministic template summary is used.

## Consequences
Up to one minute of publish delay. The rules eval uses template drafts, so it shows the rules behave as specified, not their accuracy on real copy.
