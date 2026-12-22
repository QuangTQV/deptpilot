# ADR-0012: Dashboard and list pagination

## Context
Spec 4.11 asks for a Next.js dashboard for reviewers. Lists were ordered by a random UUID, so "newest
first" did not hold and offset paging would skip or repeat rows while new rows arrive.

## Decision
- `apps/web`: Next.js 15 App Router, TypeScript, Tailwind, TanStack Query, hand-written shadcn-style
  components. The browser only talks to its own origin; `/api/*` is rewritten to the FastAPI service, so
  the HttpOnly session cookie stays first-party and the API needs no CORS.
- Navigation and buttons are filtered by the permissions from `/auth/me`. That is convenience only: the
  API still authorises every request.
- Lists (invoices, drafts, leaves) page by keyset on `(created_at, id)` descending with an opaque cursor
  `<iso timestamp>~<uuid>`; a malformed cursor returns `invalid_cursor` (422).
- The original invoice file is served by the API, scoped like the detail view and audited.
- Playwright smoke tests run the three spec flows against the full Compose stack in CI.

## Consequences
- One more image (`deptpilot-web`, non-root, standalone output) in Compose and CI.
- No CSRF token: SameSite=Lax plus same-origin requests is the protection (see the threat model).
