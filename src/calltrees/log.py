"""Logging setup for the service.

Two formats, chosen by CALLTREES_LOG_FORMAT:

    text  (default)  one readable line per event, for a terminal
    json             one JSON object per line, for Filebeat -> Elasticsearch

The JSON form is what production wants: every field (level, logger, job_id,
provider, http_status, duration_ms, ...) is already structured, so Filebeat
ships it straight to Elastic with no Grok parsing and you filter on the fields
directly.

Correlation. A `job_id` and a per-HTTP-request `request_id`, set through
contextvars, are injected into *every* log record by ContextFilter -- including
records emitted deep in the engine's worker threads. So one build's whole
lifecycle (the API request, the job, each provider call, the failure) shares
ids you can pivot on in Elastic. `investigate a failure` = filter
`level:ERROR` -> read its `job_id` -> filter that `job_id` for the full story.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

__all__ = [
    "setup_logging",
    "default_level",
    "default_format",
    "job_context",
    "request_context",
    "new_id",
]

SERVICE = "calltrees"

# Set by the service layer; read by ContextFilter for every record. contextvars
# carry correctly across await points and, when copied, across worker threads.
_job_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("job_id", default=None)
_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

# Attributes already on a stock LogRecord; anything else a caller attaches via
# `extra=` is a structured field we want to emit.
_STANDARD = set(
    logging.makeLogRecord({}).__dict__
) | {"message", "asctime", "job_id", "request_id", "taskName"}


class ContextFilter(logging.Filter):
    """Stamp the current job_id / request_id onto every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        # setattr, not record.job_id = ...: LogRecord has no such attribute in
        # its type stub; these are our own additions read back via getattr.
        record.__dict__["job_id"] = _job_id.get()
        record.__dict__["request_id"] = _request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Filebeat's json.keys_under_root reads it as-is."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, object] = {
            "@timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "service": SERVICE,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("job_id", "request_id"):
            value = getattr(record, key, None)
            if value is not None:
                data[key] = value
        # Structured fields passed via extra={...}.
        for key, value in record.__dict__.items():
            if key not in _STANDARD and not key.startswith("_"):
                data[key] = value
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    """Readable single line; appends [job=... req=...] when either is set."""

    def __init__(self) -> None:
        super().__init__(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"
        )

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        tags = []
        job_id = getattr(record, "job_id", None)
        request_id = getattr(record, "request_id", None)
        if job_id:
            tags.append(f"job={job_id}")
        if request_id:
            tags.append(f"req={request_id}")
        return f"{line}  [{' '.join(tags)}]" if tags else line


def default_level() -> str:
    return os.environ.get("CALLTREES_LOG_LEVEL", "info")


def default_format() -> str:
    return os.environ.get("CALLTREES_LOG_FORMAT", "text")


def setup_logging(level: str | None = None, fmt: str | None = None) -> None:
    """Install a single handler on the root logger, our formatter + filter.

    uvicorn's own loggers propagate to root (we pass log_config=None), so they
    pick up the same format -- one consistent stream to ship.
    """
    level_name = (level or default_level()).upper()
    format_name = (fmt or default_format()).lower()

    handler = logging.StreamHandler()
    handler.addFilter(ContextFilter())
    handler.setFormatter(JsonFormatter() if format_name == "json" else TextFormatter())

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(getattr(logging, level_name, logging.INFO))
    root.addHandler(handler)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


@contextmanager
def job_context(job_id: str) -> Iterator[None]:
    token = _job_id.set(job_id)
    try:
        yield
    finally:
        _job_id.reset(token)


@contextmanager
def request_context(request_id: str) -> Iterator[None]:
    token = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(token)
