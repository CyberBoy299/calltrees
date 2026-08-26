"""Optional X-API-Key check.

Enabled only when CALLTREES_API_KEY is set; on a closed internal network the
service commonly runs without it. Health and the docs stay open so a load
balancer can probe and a human can read.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

__all__ = ["ApiKeyMiddleware", "PUBLIC_PATHS"]

# Probed by infrastructure, so these must not require a key.
PUBLIC_PATHS = {"/api/health", "/docs", "/redoc", "/openapi.json"}


class ApiKeyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, api_key: str, public_paths: set[str] | None = None):
        super().__init__(app)
        self._api_key = api_key
        self._public_paths = public_paths or PUBLIC_PATHS

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        # Only the API is guarded; the served UI and its assets stay open
        # (the UI itself sends the key with every /api call).
        if (
            not path.startswith("/api")
            or path in self._public_paths
            or request.method == "OPTIONS"
        ):
            return await call_next(request)
        if request.headers.get("X-API-Key") != self._api_key:
            return JSONResponse(
                status_code=401, content={"detail": "missing or invalid X-API-Key"}
            )
        return await call_next(request)
