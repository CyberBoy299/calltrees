"""Shared test fixtures.

The cascade is a planted dataset with a known shape, so every suite is
pinned to the same expectations.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from calltrees import FieldMap, LocalCallSource, TreeParams, parse_records

# The committed example configs, resolved from this file rather than from the
# shell's working directory: `pytest` is run from the repository root as often
# as from `backend/`, and a test that only passes from one of them is a trap.
CONFIGS = Path(__file__).resolve().parents[1] / "config"


def example(name: str) -> str:
    """The path to one of the shipped example config files."""
    return str(CONFIGS / name)

ANCHOR = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
ANCHOR_ISO = "2026-07-20T12:00:00Z"
ANCHOR_EPOCH = ANCHOR.timestamp()


def number(index: int) -> str:
    return f"+1555010{index:04d}"


def at(minutes: float) -> str:
    return (ANCHOR + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def record(call_id: str, caller: int, receiver: int, begin: float, finish: float) -> dict:
    return {
        "call_id": call_id,
        "caller": number(caller),
        "receiver": number(receiver),
        "start_time": at(begin),
        "end_time": at(finish),
    }


CASCADE = [
    record("c001", 2, 1, 0, 2),
    record("c002", 3, 1, -1, 0.5),
    record("c003", 4, 2, -10, -4),
    record("c004", 5, 2, -2, -0.5),
    record("c005", 6, 3, -8, -5),
    record("c006", 7, 4, -20, -13),
    record("c007", 8, 5, -9, -6),
    record("c008", 9, 7, -30, -22),
]

DECOYS = [
    record("d001", 50, 2, -3, -2.917),   # 5s: only the length filter rejects it
    record("d002", 51, 2, -180, -175),   # gap far beyond any window
    record("d003", 52, 1, -180, -175),   # reaches the sink, but off-anchor
    record("d004", 1, 53, 1, 3),         # decoy upwards; a real layer downwards
]

ALL_RECORDS = CASCADE + DECOYS
SINK = number(1)


def up_params(**overrides) -> TreeParams:
    # start/end reproduce the old anchor +/- window band exactly, so every
    # test pinned against ANCHOR_ISO keeps its original meaning.
    defaults = {
        "start_time": at(-5),
        "end_time": at(5),
        "time_difference_between_calls": 300,
        "phone_numbers_expansion": [SINK],
        "is_tree_up": True,
        "max_layers": 4,
        "minimal_call_length": 30,
    }
    defaults.update(overrides)
    return TreeParams(**defaults)


def source_for(records=None, minimal_call_length: float = 30,
               fields: FieldMap = FieldMap()) -> LocalCallSource:
    report = parse_records(records if records is not None else ALL_RECORDS,
                           fields, minimal_call_length)
    assert not report.errors, [str(e) for e in report.errors]
    return LocalCallSource(report.calls)


def ids(result) -> list[str]:
    return sorted(node.call.call_id for node in result.walk())


def children_of(node) -> list[str]:
    return [child.call.call_id for child in node.children]


def trees(result, forest: int = 0) -> list:
    return result.forests[forest].trees


def grouping(result, forest: int = 0) -> list[list[str]]:
    """Root call ids per tree -- the grouping, which is what merging decides."""
    return [[root.call.call_id for root in tree.roots]
            for tree in trees(result, forest)]


def node(result, call_id: str):
    """The single node holding a call. Raises if a call somehow got two."""
    found = [n for n in result.walk() if n.call.call_id == call_id]
    assert len(found) == 1, f"{call_id} appears {len(found)} time(s), expected 1"
    return found[0]
