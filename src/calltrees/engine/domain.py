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

    caller_name/receiver_name are OPTIONAL display labels the source may carry
    alongside the numbers (a subscriber's full name, say). They never take part
    in linking -- only the numbers do -- so a record missing them is not
    rejected; the name is simply left blank.
    """

    call_id: str = "call_id"
    caller: str = "caller"
    receiver: str = "receiver"
    start: str = "start_time"
    end: str = "end_time"
    caller_name: str = "caller_name"
    receiver_name: str = "receiver_name"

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
    # Display-only labels; excluded from comparison so identity, sort order and
    # deduplication stay keyed on (start, end, call_id, caller, receiver) alone.
    caller_name: str = field(default="", compare=False)
    receiver_name: str = field(default="", compare=False)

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
            "caller_name": self.caller_name,
            "receiver_name": self.receiver_name,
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

    def layers(self) -> int:
        """Expansion steps below the root -- tiers minus one.

        Counted the same way as max_layers, so "at least 2 layers" means the
        same thing whether you are capping growth or filtering the result.
        """
        return self.depth() - 1

    def width(self) -> int:
        """The widest tier: the most calls sharing one layer.

        A straight chain is width 1 however far it runs; width only rises
        where several calls converge on (or spread from) one number at the
        same remove. That makes it the natural companion to depth -- one
        measures how far a tree reaches, the other how much it branches.
        """
        per_layer: dict[int, int] = {}
        for node in self.walk():
            per_layer[node.layer] = per_layer.get(node.layer, 0) + 1
        return max(per_layer.values(), default=0)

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

    phone_numbers_circle is the opposite: a closed circle. When set, trees may
    only contain these numbers (plus the seeds). With seeds, roots still start
    at the seeds but every linked party must be in the circle; without seeds,
    every circle number is a seed. Because the set of numbers a tree can ever
    visit is then known up front, the builder prefetches the whole circle in
    one batched fetch instead of one round trip per layer -- against a remote
    provider this collapses N sequential layer fetches into one parallel
    batch. Exposed to HTTP providers as {{circle}} for server-side filtering,
    and enforced here regardless. The deny-list wins where they overlap.

    minimal_tree_layers and minimal_tree_width discard whole trees once the
    forest has grown, keeping only those that reach minimal_tree_layers
    expansion steps deep AND minimal_tree_width calls across their widest tier.
    A wide search range surfaces every root in it, most of which are lone calls
    that went nowhere; these two are how you ask for only the trees with some
    shape to them. They filter the RESULT and never the search -- expansion
    still explores everything, because a tree that ends up deep or wide is only
    known to be so after it is built.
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
    phone_numbers_circle: Sequence[str] = ()
    minimal_tree_layers: int = 0
    minimal_tree_width: int = 0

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
        if self.minimal_tree_layers < 0:
            raise ConfigError("minimal_tree_layers must not be negative")
        if self.minimal_tree_width < 0:
            raise ConfigError("minimal_tree_width must not be negative")
        if self.minimal_tree_layers > self.max_layers:
            # Growth stops at max_layers, so no tree could ever clear the bar.
            # Silently returning an empty forest would read as "nothing found".
            raise ConfigError(
                f"minimal_tree_layers ({self.minimal_tree_layers}) exceeds max_layers "
                f"({self.max_layers}); no tree could ever reach it"
            )
        if self.max_call_duration <= 0:
            raise ConfigError("max_call_duration must be positive")
        if not self.phone_numbers_expansion and not self.phone_numbers_circle:
            raise ConfigError(
                "need at least one number in phone_numbers_expansion or "
                "phone_numbers_circle"
            )
        try:
            start, end = to_epoch(self.start_time), to_epoch(self.end_time)
        except RecordError as exc:
            raise ConfigError(str(exc)) from None
        if end < start:
            raise ConfigError("end_time must not be before start_time")
