# ADR-0003: Log format, request id and error handling

**Status:** accepted · M0

- Logs are JSON, one line per event, with a fixed allow-list of extra fields (`app/core/logging.py`). Anything else passed to a logger is dropped, which keeps prompts and personal data out of logs (S8). For exceptions only the type is written, never the message or traceback.
- `httpx`/`httpcore` log full request URLs at INFO; they are set to WARNING. A test found this.
- The request id comes from the caller's `X-Request-ID` only if it matches `[A-Za-z0-9._-]{8,64}`; otherwise a new UUID4 hex is used. It is echoed in the response header and in every error body.
- Unhandled exceptions are caught in the request middleware (not a FastAPI `Exception` handler), because Starlette runs that handler outside user middleware, after the request id is gone.
- The access log records the route **template** (`/items/{id}`), or `unmatched`, never the raw path.
