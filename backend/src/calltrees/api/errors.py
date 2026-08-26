"""Exception -> HTTP status, in one place.

Domain errors carry a message meant for a human; surface it rather than
letting it become an opaque 500. Routes raise the exceptions and never build
error responses themselves.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from calltrees import CallTreesError, ConfigError

from ..exceptions import JobNotFoundError, ResultNotReadyError

__all__ = ["register_error_handlers"]

logger = logging.getLogger("calltrees.api")


def _log(request: Request, status: int, exc: Exception) -> None:
    logger.warning(
        "%d %s %s: %s", status, request.method, request.url.path, exc,
        extra={"event": "api.error", "http_status": status,
               "method": request.method, "path": request.url.path,
               "detail": str(exc)},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ConfigError)
    async def config_error(request: Request, exc: ConfigError) -> JSONResponse:
        _log(request, 400, exc)
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(CallTreesError)
    async def calltrees_error(request: Request, exc: CallTreesError) -> JSONResponse:
        _log(request, 400, exc)
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(JobNotFoundError)
    async def job_not_found(request: Request, exc: JobNotFoundError) -> JSONResponse:
        _log(request, 404, exc)
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ResultNotReadyError)
    async def result_not_ready(request: Request, exc: ResultNotReadyError) -> JSONResponse:
        _log(request, 409, exc)
        return JSONResponse(status_code=409, content={"detail": str(exc)})
