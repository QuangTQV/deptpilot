# Notes for AI coding agents

1. Read `DeptPilot_Build_Spec.md`, section 0 first; it applies to the whole project. Build one milestone (section 14) at a time.
2. Record any choice the spec does not make as `docs/decisions/ADR-XXXX-*.md`.
3. Before each commit run `make check` (ruff, mypy, import-linter, vendor-SDK check, pytest). Conventional Commits.
4. Reuse proven code from the sibling project OfficePilot (`../OfficePilot`) where the spec matches it, adapting names and boundaries to this spec instead of rewriting: `authorize`/RBAC, append-only audit, Fernet field encryption, LLM gateway and providers, agent loop, hash-bound confirmation, hybrid RAG with RRF, Telegram linking. Copy only code, never data or secrets.
5. All data is synthetic. Never commit `.env`.
