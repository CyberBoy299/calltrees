"""Domain types.

Deliberately dependency-free and free of I/O, so every other module can import
these without pulling in fetching, rendering, or the service.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

__all__ = [
    "Lookup", "FieldMap", "Call", "TreeNode", "TreeParams",
    "DEFAULT_MAX_CALL_DURATION",
]

# Nothing longer than this can still be in progress at a cutoff, so it bounds
# how far back a fetch window must reach. Raise it if your data has longer calls.
DEFAULT_MAX_CALL_DURATION = 4 * 3600.0


class Lookup(StrEnum):
    """Which side of a call we are asking about, from the number's perspective."""

    TO = "to"      # calls this number received
    FROM = "from"  # calls this number placed

    @classmethod
    def for_direction(cls, is_tree_up: bool) -> Lookup:
        """An up-tree walks backwards through received calls."""
        return cls.TO if is_tree_up else cls.FROM


@dataclass(frozen=True)
class FieldMap:
    """Maps internal names onto the keys present in your JSON records.

    Adjust this to match your data rather than reshaping the data to match us.
    """

    call_id: str = "call_id"
    caller: str = "caller"
    receiver: str = "receiver"
    start: str = "start_time"
    end: str = "end_time"

    def required(self) -> tuple[str, ...]:
        return (self.caller, self.receiver, self.start, self.end)


@dataclass(frozen=True, order=True)
class Call:
    """One call detail record, normalised.

    Ordered by (start, end, call_id) so results are deterministic regardless of
    the order a source returns them in.
    """

    start: float          # epoch seconds
    end: float
    call_id: str
    caller: str
    receiver: str

    @property
    def duration(self) -> float:
        return self.end - self.start

    def party(self, lookup: Lookup) -> str:
        """The number this call is filed under for the given lookup."""
        return self.receiver if lookup is Lookup.TO else self.caller

    def as_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "caller": self.caller,
            "receiver": self.receiver,
            "start": self.start,
            "end": self.end,
            "start_iso": iso(self.start),
            "end_iso": iso(self.end),
            "duration_sec": round(self.duration, 3),
        }


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat()


@dataclass
class TreeNode:
    """A call, plus the calls that link to it one layer further out."""

    call: Call
    layer: int
    children: list[TreeNode] = field(default_factory=list)
    truncated: bool = False  # children were dropped by fan_out_limit

    def walk(self) -> Iterator[TreeNode]:
        yield self
        for child in self.children:
            yield from child.walk()

    def size(self) -> int:
        return sum(1 for _ in self.walk())

    def depth(self) -> int:
        return 1 + max((child.depth() for child in self.children), default=0)

    def leaves(self) -> Iterator[TreeNode]:
        for node in self.walk():
            if not node.children:
                yield node

    def as_dict(self) -> dict[str, Any]:
        payload = self.call.as_dict()
        payload["layer"] = self.layer
        payload["truncated"] = self.truncated
        payload["children"] = [child.as_dict() for child in self.children]
        return payload


@dataclass(frozen=True)
class TreeParams:
    """The analysis inputs.

    start_time/end_time bound the search: a root is any seed call whose
    interval overlaps [start_time, end_time], so a wide range naturally
    surfaces several unrelated roots -- several trees per seed, not one.

    time_difference_between_calls is a SEPARATE thing: the maximum gap allowed
    between two consecutive calls in a chain, reapplied at every hop while the
    tree grows. It has nothing to do with the search range -- a tight range
    can still grow a deep tree, and a wide range does not loosen how tightly
    calls must follow one another to link.

    max_layers counts EXPANSION STEPS: the deepest call sits at layer
    max_layers, so a tree has max_layers + 1 tiers of calls.

    fan_out_limit caps how many children one node may take. Without it a hub
    number -- a call centre, a hotline, a voicemail platform -- expands into
    thousands of children and the forest explodes. Nodes that hit the cap are
    marked truncated rather than silently trimmed.

    phone_numbers_exclude is a deny-list: any call whose linked party is one of
    these numbers is dropped, so a known-noise number never enters a tree and
    is never expanded. Enforced here for every source, and also exposed to HTTP
    providers as the {{exclude}} template placeholder for server-side filtering.
    """

    start_time: Any
    end_time: Any
    time_difference_between_calls: float
    phone_numbers_expansion: Sequence[str]
    is_tree_up: bool
    max_layers: int
    minimal_call_length: float = 0.0
    fan_out_limit: int | None = None
    max_call_duration: float = DEFAULT_MAX_CALL_DURATION
    phone_numbers_exclude: Sequence[str] = ()

    @property
    def lookup(self) -> Lookup:
        return Lookup.for_direction(self.is_tree_up)

    @property
    def direction(self) -> str:
        return "up" if self.is_tree_up else "down"

    def validate(self) -> None:
        """Fail loudly on nonsense rather than returning a confusing empty forest."""
        from .errors import ConfigError, RecordError
        from .parsing import to_epoch

        if self.time_difference_between_calls < 0:
            raise ConfigError("time_difference_between_calls must not be negative")
        if self.max_layers < 0:
            raise ConfigError("max_layers must not be negative")
        if self.minimal_call_length < 0:
            raise ConfigError("minimal_call_length must not be negative")
        if self.fan_out_limit is not None and self.fan_out_limit < 1:
            raise ConfigError("fan_out_limit must be at least 1 when set")
        if self.max_call_duration <= 0:
            raise ConfigError("max_call_duration must be positive")
        if not self.phone_numbers_expansion:
            raise ConfigError("phone_numbers_expansion needs at least one number")
        try:
            start, end = to_epoch(self.start_time), to_epoch(self.end_time)
        except RecordError as exc:
            raise ConfigError(str(exc)) from None
        if end < start:
            raise ConfigError("end_time must not be before start_time")
