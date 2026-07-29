"""In-memory source: the whole dataset is already loaded.

Used for file input, for tests, and as the reference implementation a remote
source must agree with.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence

from ..domain import Call, Lookup
from .stats import SourceStats

__all__ = ["LocalCallSource"]


class LocalCallSource:
    """Calls indexed by both parties, each list sorted by start time.

    The time bounds are applied with a bisect rather than a scan. That is
    irrelevant for a few thousand records and matters a great deal for a few
    million, which is the size real CDR exports arrive in.
    """

    def __init__(self, calls: Iterable[Call]):
        self._calls = sorted(calls)
        self._by: dict[Lookup, dict[str, list[Call]]] = {Lookup.TO: {}, Lookup.FROM: {}}
        for call in self._calls:
            self._by[Lookup.TO].setdefault(call.receiver, []).append(call)
            self._by[Lookup.FROM].setdefault(call.caller, []).append(call)

        # parallel start-time lists, so bisect can bound each bucket
        self._starts = {
            lookup: {number: [c.start for c in bucket] for number, bucket in index.items()}
            for lookup, index in self._by.items()
        }
        self.max_duration = max((c.duration for c in self._calls), default=0.0)
        # Counted for parity with the remote source, so a local build reports the
        # same performance shape. Being in memory, requests and cache_hits stay 0.
        self.stats = SourceStats()

    def __len__(self) -> int:
        return len(self._calls)

    @property
    def calls(self) -> list[Call]:
        return list(self._calls)

    def fetch(
        self,
        numbers: Sequence[str],
        lookup: Lookup,
        since: float,
        until: float,
    ) -> dict[str, list[Call]]:
        index = self._by[lookup]
        starts = self._starts[lookup]
        found: dict[str, list[Call]] = {}

        self.stats.lookups += 1
        self.stats.numbers_fetched += len(numbers)
        for number in numbers:
            bucket = index.get(number)
            if not bucket:
                found[number] = []
                continue

            # A call overlapping `since` may have started up to max_duration
            # earlier, so widen the lower bound before slicing.
            lo = bisect_left(starts[number], since - self.max_duration)
            hi = bisect_right(starts[number], until)
            matched = [c for c in bucket[lo:hi] if c.end >= since and c.start <= until]
            found[number] = matched
            self.stats.records_received += len(matched)

        return found
