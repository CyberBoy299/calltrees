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
    "Lookup", "FieldMap", "FieldSpec", "field_label",
    "Call", "TreeNode", "Tree", "TreeParams",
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

    @property
    def opposite(self) -> Lookup:
        """The other side of the same call.

        Used to recognise a provider that answered about the right numbers on
        the wrong side -- rows that cannot extend the tree, but whose presence
        says the query reached the data and asked it the wrong question.
        """
        return Lookup.FROM if self is Lookup.TO else Lookup.TO

    @property
    def role_noun(self) -> str:
        """What the looked-up number is, in the rows this lookup wants."""
        return "receiver" if self is Lookup.TO else "caller"


FieldSpec = str | Sequence[str]


def _spec(value: FieldSpec) -> tuple[str, ...]:
    """One key, or several to try in order, normalised to a tuple."""
    names = (value,) if isinstance(value, str) else tuple(str(name) for name in value)
    names = tuple(name for name in names if name)
    if not names:
        raise ValueError("a field needs at least one key name")
    return names


def field_label(names: Sequence[str]) -> str:
    """How a field is named in a message: `caller`, or `a_number|calling_party`."""
    return "|".join(names)


@dataclass(frozen=True)
class FieldMap:
    """Maps internal names onto the keys present in your JSON records.

    Adjust this to match your data rather than reshaping the data to match us.

    Every field may name ONE key or a LIST of candidate keys, tried in order
    until one the record actually carries is found:

        FieldMap(caller=["calling_party", "a_number", "msisdn_a"])

    which is how one mapping covers a provider whose rows are not uniform --
    an endpoint that renamed a column, a feed that merged two historical
    formats. A key present but null counts as absent, because the provider that
    returns every column and nulls the ones it has no value for is exactly the
    case fallbacks exist for. Whatever you pass, the attributes read back as
    tuples.

    caller_name/receiver_name carry the party's OPTIONAL IDENTIFICATION: free
    text the source may put anything in -- a person, a role, an employer, an
    area, or several of those in one string. The views call it "identification"
    for that reason; the field keeps the older `_name` spelling because it is
    the wire contract, and renaming it would break every provider mapping and
    every reader of the JSON and CSV output. They never take part in linking --
    only the numbers do -- so a record missing them is not rejected; the
    identification is simply left blank.
    """

    call_id: FieldSpec = "call_id"
    caller: FieldSpec = "caller"
    receiver: FieldSpec = "receiver"
    start: FieldSpec = "start_time"
    end: FieldSpec = "end_time"
    caller_name: FieldSpec = "caller_name"
    receiver_name: FieldSpec = "receiver_name"

    NAMES = ("call_id", "caller", "receiver", "start", "end",
             "caller_name", "receiver_name")

    # Set by __post_init__; declared so the frozen dataclass has a slot for it
    # and mypy knows its shape. Not a field -- it is derived, not configured.
    _required: tuple[tuple[str, ...], ...] = field(
        default=(), init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        # Normalise once, here, so every reader sees tuples and no other module
        # has to care whether it was given a string or a list.
        for name in self.NAMES:
            object.__setattr__(self, name, _spec(getattr(self, name)))
        # And build the required-field tuple once, for the same reason one step
        # further on: it is a pure function of an immutable mapping, but it is
        # asked for once PER RECORD, so recomputing it made four tuples per call
        # and dominated the parse of a large fetch. Cached here rather than
        # memoised at the call site, so every caller gets it.
        object.__setattr__(self, "_required", tuple(
            _spec(names)
            for names in (self.caller, self.receiver, self.start, self.end)
        ))

    def required(self) -> tuple[tuple[str, ...], ...]:
        """The fields a record cannot be read without, each as its candidates.

        Normalised, so no caller needs a cast. Computed in __post_init__, which
        a dataclass always runs -- the older version re-normalised on every call
        to avoid trusting that, and paid for the doubt on every row of every
        fetch.
        """
        return self._required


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
    # Display-only identifications; excluded from comparison so identity, sort
    # order and deduplication stay keyed on
    # (start, end, call_id, caller, receiver) alone.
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
    """A call, plus the calls that link to it one layer further out.

    A call gets exactly ONE node in a tree, however many parents reach it.
    children is therefore a spanning tree over what is really a graph, and
    also_links_to carries the rest: calls that link here but are already in
    the tree under some other parent. Views that draw calls as edges between
    numbers (the graph) show that reality directly; views that indent
    (the text and list trees) show the spanning tree and note the extra links.
    """

    call: Call
    layer: int
    children: list[TreeNode] = field(default_factory=list)
    truncated: bool = False  # children were dropped by fan_out_limit
    # call_ids of calls that link to this one but are already in this tree
    also_links_to: list[str] = field(default_factory=list)
    # Where this call falls among the calls between the same ordered pair in
    # the same tree. 1 of 1 unless the two numbers spoke more than once.
    repeat_index: int = 1
    repeat_count: int = 1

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
        payload["also_links_to"] = list(self.also_links_to)
        payload["repeat_index"] = self.repeat_index
        payload["repeat_count"] = self.repeat_count
        payload["children"] = [child.as_dict() for child in self.children]
        return payload


@dataclass
class Tree:
    """One episode: every root call that belongs to it, and all that grew out.

    A tree may hold SEVERAL root calls, because two roots are one episode when
    either of these holds:

      * their gap sits inside the window -- the seed working through a list of
        numbers one after the other is one burst of activity, not one tree per
        call it made;
      * their branches meet -- a call reachable from both is a single node, so
        whatever reached it is a single tree.

    That is what makes trees disjoint: within a seed, a call appears in exactly
    one tree, exactly once. Anything that would have put it in two put those
    two together instead.
    """

    roots: list[TreeNode] = field(default_factory=list)

    def walk(self) -> Iterator[TreeNode]:
        for root in self.roots:
            yield from root.walk()

    def size(self) -> int:
        return sum(1 for _ in self.walk())

    def depth(self) -> int:
        """Tiers of calls. Layers are BFS distance from the nearest root, so
        this is the deepest layer reached rather than a per-root recursion."""
        return max((node.layer for node in self.walk()), default=-1) + 1

    def layers(self) -> int:
        """Expansion steps below the roots -- tiers minus one, as max_layers counts."""
        return max(self.depth() - 1, 0)

    def width(self) -> int:
        """The widest tier: the most calls sharing one layer.

        Counted across the whole tree, so several roots in one episode make it
        wide at layer 0 -- which is what they are.
        """
        per_layer: dict[int, int] = {}
        for node in self.walk():
            per_layer[node.layer] = per_layer.get(node.layer, 0) + 1
        return max(per_layer.values(), default=0)

    def leaves(self) -> Iterator[TreeNode]:
        for node in self.walk():
            if not node.children:
                yield node

    def cross_links(self) -> int:
        """Links to a call already in this tree, held outside the spanning tree."""
        return sum(len(node.also_links_to) for node in self.walk())

    def as_dict(self) -> dict[str, Any]:
        return {
            "roots": [root.as_dict() for root in self.roots],
            "root_count": len(self.roots),
            "calls": self.size(),
            "layers": self.layers(),
            "width": self.width(),
            "cross_links": self.cross_links(),
        }


@dataclass(frozen=True)
class TreeParams:
    """The analysis inputs.

    start_time/end_time bound the search: a root is any seed call whose
    interval overlaps [start_time, end_time], so a wide range naturally
    surfaces several unrelated roots. Roots only stay unrelated while they
    really are: see time_difference_between_calls below.

    time_difference_between_calls is a SEPARATE thing: the maximum gap allowed
    between two consecutive calls in a chain, reapplied at every hop while the
    tree grows. It has nothing to do with the search range -- a tight range
    can still grow a deep tree, and a wide range does not loosen how tightly
    calls must follow one another to link. The same window also decides which
    ROOTS belong together: roots no further apart than this are one episode
    and grow one tree, so a seed working through several numbers in quick
    succession reads as the single burst it was rather than one tree per call.

    max_layers counts EXPANSION STEPS: the deepest call sits at layer
    max_layers, so a tree has max_layers + 1 tiers of calls.

    minimal_call_length and maximal_call_length bracket the calls that enter
    the forest at all: shorter than the first or longer than the second and the
    record is counted as filtered rather than parsed. Both are in seconds and
    both are off at 0 -- which for the maximum means "no ceiling", since a call
    of length zero is not a thing to ask for. They filter at PARSE time, so a
    call outside the bracket is never linked, never expanded from, and never
    reachable; that is the point of them, and it is why the counts are reported
    rather than swallowed.

    maximal_call_length is not max_call_duration, and the two are easy to
    confuse. max_call_duration is the LONGEST CALL THE DATA MIGHT HOLD, and it
    only widens the time range that gets fetched (see `search_bounds`) so no
    linkable call is missed; set it too low and calls go missing. This is a
    filter the analyst asked for: drop the calls that are too long to be the
    thing being looked for -- a night-long line left open, a conference bridge
    -- and it never changes what is fetched.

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
    maximal_call_length: float = 0.0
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
        if self.maximal_call_length < 0:
            raise ConfigError("maximal_call_length must not be negative")
        if (
            self.maximal_call_length
            and self.maximal_call_length < self.minimal_call_length
        ):
            # No call can be both, so every record would be rejected and the
            # forest would come back empty as though the data held nothing.
            raise ConfigError(
                f"maximal_call_length ({self.maximal_call_length}) is below "
                f"minimal_call_length ({self.minimal_call_length}), so no call "
                "could pass both"
            )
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
