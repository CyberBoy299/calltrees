"""HTTP request logging.

One structured log line per request with method, path, status, and duration,
plus a `request_id` set in the log context for the life of the request -- so
everything a request triggers (validation errors, the job it creates) shares
that id. Health checks log at debug so a load balancer probing every few
seconds does not drown the stream.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from ..log import new_id, request_context

__all__ = ["RequestLogMiddleware"]

logger = logging.getLogger("calltrees.request")

# Probed constantly by infrastructure; keep it out of the info stream.
_QUIET_PATHS = {"/api/health"}


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or new_id()
        started = time.monotonic()
        with request_context(request_id):
            response = await call_next(request)
            duration_ms = round((time.monotonic() - started) * 1000)
            level = (
                logging.DEBUG if request.url.path in _QUIET_PATHS else logging.INFO
            )
            logger.log(
                level,
                "%s %s -> %s (%dms)",
                request.method, request.url.path, response.status_code, duration_ms,
                extra={
                    "event": "http.request",
                    "method": request.method,
                    "path": request.url.path,
                    "http_status": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            # Let a client correlate its call with server logs.
            response.headers["X-Request-ID"] = request_id
            return response
