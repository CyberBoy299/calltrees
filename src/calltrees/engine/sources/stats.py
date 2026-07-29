"""Per-build fetch counters, shared by every CallSource.

The builder issues one batched fetch per layer, so these numbers describe how
much work a build actually cost -- the thing you watch when tuning performance.
An in-memory source leaves the network fields (requests, cache_hits) at zero;
they only mean something for a remote provider.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["SourceStats"]


@dataclass
class SourceStats:
    lookups: int = 0            # batched fetch() calls -- roughly one per layer
    requests: int = 0           # network requests sent (0 for in-memory sources)
    cache_hits: int = 0         # numbers answered from an earlier fetch this build
    numbers_fetched: int = 0    # distinct numbers looked up
    records_received: int = 0   # rows the source returned
    records_rejected: int = 0   # rows that failed to parse

    def as_dict(self) -> dict:
        return dict(self.__dict__)

    def merge(self, other: SourceStats) -> None:
        """Fold another source's counters in -- used to aggregate routed children."""
        self.lookups += other.lookups
        self.requests += other.requests
        self.cache_hits += other.cache_hits
        self.numbers_fetched += other.numbers_fetched
        self.records_received += other.records_received
        self.records_rejected += other.records_rejected
