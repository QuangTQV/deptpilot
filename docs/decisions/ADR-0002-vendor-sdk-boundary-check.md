# ADR-0002: Vendor SDK boundary is checked by a script, not only import-linter

**Status:** accepted · M0

Rule 7 says vendor SDKs (`openai`, `anthropic`, …) may be imported only in `app/llm/providers/`. import-linter contracts only see imports between modules of our own package unless every vendor package is installed and listed, so a vendor SDK that is not installed yet would slip through. `scripts/check_vendor_imports.py` parses every file under `apps/api/app` with `ast` and fails on any import of a listed vendor package outside `llm/providers/`. CI runs it, and `tests/test_vendor_imports.py` tests it. import-linter still enforces the layer rules of section 3.2 (`core` ↛ `modules`, `rbac` ↛ `agent`/`modules`, `modules` ↛ `llm.providers`).
