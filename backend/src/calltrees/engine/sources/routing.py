"""A CallSource that routes each number to a child source by phone prefix.

Some providers partition one database across several endpoints, each serving a
fixed set of phone prefixes: you must query endpoint A for `+1...` numbers and
endpoint B for `+972...`. To the builder this is a single source; underneath,
each requested number is sent to the endpoint that owns its prefix, and the
results merge back into one `{number: calls}` map. Every child keeps its own
cache and rate limiter, exactly as if it were queried on its own.

The builder cannot tell this apart from any other CallSource -- routing is
entirely contained here, including what to do about a number no endpoint
serves: report it and leave it unexpanded. See RoutingCallSource.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..domain import Call, Lookup
from .protocol import CallSource
from .stats import SourceStats

__all__ = ["PrefixRoute", "RoutingCallSource"]

Progress = Callable[[str], None]


@dataclass(frozen=True)
class PrefixRoute:
    """One endpoint and the phone prefixes it serves."""

    prefixes: tuple[str, ...]
    source: CallSource


class RoutingCallSource:
    """Dispatches numbers to child sources by longest-matching prefix.

    `default` catches numbers that match no prefix. Without one, an unroutable
    number is REPORTED AND SKIPPED rather than failing the build: there is no
    endpoint that could answer for it, so there is nothing to ask, and a
    foreign number turning up two hops out is a normal thing for a real cascade
    to do -- not a reason to throw away everything already found. The number
    still appears as a party on the call that reached it; it is simply not
    expanded any further.

    Skipped numbers are named through `progress`, once each, and counted in
    `unroutable` -- the one thing that must not happen is a hole nobody
    mentions.
    """

    def __init__(
        self,
        routes: Sequence[PrefixRoute],
        default: CallSource | None = None,
        progress: Progress | None = None,
    ):
        self._default = default
        self._say = progress or (lambda message: None)
        # A dict, not a set, so "the order first seen" is actually true.
        self._unroutable: dict[str, None] = {}
        # Flatten to (prefix, source) and try longest prefixes first, so a more
        # specific route ("+1555") wins over a broader one ("+1").
        self._table: list[tuple[str, CallSource]] = sorted(
            ((prefix, route.source) for route in routes for prefix in route.prefixes),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )

    @property
    def stats(self) -> SourceStats:
        """Combined counters across every routed endpoint, for reporting.

        Each child keeps its own; a routed provider's cost is their sum.
        """
        total = SourceStats()
        seen: set[int] = set()
        children = [source for _, source in self._table]
        if self._default is not None:
            children.append(self._default)
        for source in children:
            child = getattr(source, "stats", None)
            if child is not None and id(source) not in seen:
                seen.add(id(source))
                total.merge(child)
        return total

    @property
    def unroutable(self) -> tuple[str, ...]:
        """Every number skipped for want of a route, in the order first seen."""
        return tuple(self._unroutable)

    def _match(self, number: str) -> CallSource | None:
        for prefix, source in self._table:
            if number.startswith(prefix):
                return source
        return self._default

    def fetch(
        self,
        numbers: Sequence[str],
        lookup: Lookup,
        since: float,
        until: float,
    ) -> dict[str, list[Call]]:
        by_source: dict[CallSource, list[str]] = {}
        unmatched: list[str] = []
        for number in numbers:
            source = self._match(number)
            if source is None:
                unmatched.append(number)
            else:
                by_source.setdefault(source, []).append(number)

        # No endpoint owns these prefixes, so there is nothing to ask. Say so
        # and carry on -- but only the first time each is seen, or a number
        # that reappears every layer would fill the log with the same line.
        fresh = [n for n in unmatched if n not in self._unroutable]
        if fresh:
            self._unroutable.update(dict.fromkeys(fresh))
            shown = ", ".join(fresh[:3])
            more = f" and {len(fresh) - 3} more" if len(fresh) > 3 else ""
            self._say(
                f"no prefix route for {len(fresh)} number(s): {shown}{more} "
                f"-- not queried, so they are not expanded further"
            )

        result: dict[str, list[Call]] = {}
        for source, group in by_source.items():
            result.update(source.fetch(group, lookup, since, until))
        # The contract: a key for every requested number, even a duplicate.
        for number in numbers:
            result.setdefault(number, [])
        return result
