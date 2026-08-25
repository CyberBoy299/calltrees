"""Exception hierarchy.

One base class so callers can catch everything this package raises without
also swallowing genuine bugs.
"""

from __future__ import annotations

import socket
import urllib.parse

__all__ = [
    "CallTreesError", "ConfigError", "RecordError",
    "SourceError", "RateLimited", "unreachable",
]


def unreachable(url: str, reason: object) -> str:
    """One sentence for a request that never got an answer.

    Every HTTP-speaking corner of this codebase reports a dead endpoint the
    same way, and the case worth spelling out is name resolution. urllib hands
    it over as `URLError(gaierror(...))`, whose text -- "[Errno 8] nodename nor
    servname provided, or not known" on BSD and macOS, "[Errno -2] Name or
    service not known" on glibc -- names neither the host that failed nor
    anything the reader can act on, and reads like the service is down when
    nothing has been asked of it yet.

    So the message names the host, and says which of the two questions to ask.
    Inside a cluster the answer is nearly always the second one: the name is
    right for the network the config was written on and wrong for the one the
    pod is in.
    """
    if not isinstance(reason, socket.gaierror):
        return f"cannot reach {url}: {reason}"
    host = urllib.parse.urlsplit(url).hostname or url
    return (
        f"cannot reach {url}: the hostname {host!r} does not resolve from here "
        f"({reason}). Nothing was asked of the service, so this is a name "
        f"rather than an outage: check it is spelled as THIS network knows it "
        f"-- inside a cluster an internal host usually needs its full domain "
        f"-- and that this pod can reach the DNS server that holds it."
    )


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
