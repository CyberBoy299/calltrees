"""Exception hierarchy.

One base class so callers can catch everything this package raises without
also swallowing genuine bugs.
"""

from __future__ import annotations

__all__ = [
    "CallTreesError", "ConfigError", "RecordError",
    "SourceError", "RateLimited",
]


class CallTreesError(Exception):
    """Base for every error this package raises deliberately."""


class ConfigError(CallTreesError):
    """Parameters or configuration that cannot produce a meaningful result."""


class RecordError(CallTreesError):
    """A single record could not be parsed.

    Carries the record's position so a batch can report every bad row at once
    instead of dying on the first.

    `kind` is what the row failed AT, with any per-row detail stripped out, so
    a batch can be summarised by cause. It defaults to the message, which is
    right whenever the message is already the same for every row that fails
    that way ("missing field(s): B_PHONE_NUMBER"); pass it explicitly where
    the message quotes the offending value and would otherwise put every row
    in a group of its own.
    """

    def __init__(self, message: str, index: int | None = None,
                 call_id: str | None = None, kind: str | None = None):
        super().__init__(message)
        self.message = message
        self.index = index
        self.call_id = call_id
        self.kind = kind or message

    def __str__(self) -> str:
        where = []
        if self.index is not None:
            where.append(f"record {self.index}")
        if self.call_id:
            where.append(f"call {self.call_id}")
        return f"{': '.join(where)}: {self.message}" if where else self.message


class SourceError(CallTreesError):
    """A call source failed to answer."""


class RateLimited(SourceError):
    """The service answered 429.

    Raise this from your fetch function. Pass retry_after (seconds) when the
    response carries the header -- the limiter honors it exactly instead of
    guessing.
    """

    def __init__(self, retry_after: float | None = None):
        super().__init__(f"rate limited (retry_after={retry_after})")
        self.retry_after = retry_after
