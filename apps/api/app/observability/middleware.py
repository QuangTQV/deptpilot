"""Request id propagation and one structured access log line per request."""

import json
import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_body
from app.core.request_context import new_request_id, reset_request_id, set_request_id
from app.observability import metrics

logger = logging.getLogger("deptpilot.access")

REQUEST_ID_HEADER = "x-request-id"


class RequestContextMiddleware:
    """Pure ASGI middleware so the request id also covers exception handlers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = None
        for name, value in scope.get("headers", []):
            if name == REQUEST_ID_HEADER.encode():
                incoming = value.decode("latin-1")
                break
        request_id = new_request_id(incoming)
        token = set_request_id(request_id)
        started = time.perf_counter()
        status_code = 500
        started_response = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, started_response
            if message["type"] == "http.response.start":
                started_response = True
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            # Exception type only: messages and tracebacks can carry request content (S8).
            logger.error("unhandled error", exc_info=exc, extra={"event": "unhandled_error"})
            status_code = 500
            if not started_response:
                body = json.dumps(error_body("internal_error", "Internal server error")).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 500,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (REQUEST_ID_HEADER.encode(), request_id.encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
        finally:
            route = scope.get("route")
            # Route template (low cardinality), never the raw path with ids in it.
            template = getattr(route, "path", None) or "unmatched"
            seconds = time.perf_counter() - started
            metrics.http_requests_total.labels(
                template, scope.get("method", ""), str(status_code)
            ).inc()
            metrics.http_request_duration_seconds.labels(template).observe(seconds)
            logger.info(
                "request",
                extra={
                    "event": "http_request",
                    "route": template,
                    "method": scope.get("method"),
                    "status": status_code,
                    "latency_ms": round(seconds * 1000, 2),
                },
            )
            reset_request_id(token)
