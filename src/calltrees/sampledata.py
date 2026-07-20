"""A synthetic dataset with a known answer.

Ships inside the package so `calltrees sample` works from an unzipped copy
with no network and no extra files. Every decoy fails for a DIFFERENT reason,
which is what makes the fixture useful: a dataset where everything is rejected
the same way cannot tell a filter bug from a linking bug.

Cascade, read bottom-up (is_tree_up, seed +15550100001):

    ...0009 -> ...0007 -> ...0004 -> ...0002 -> SINK
                          ...0008 -> ...0005 -> SINK
                                     ...0006 -> ...0003 -> SINK
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

__all__ = ["ANCHOR", "SINK", "build_sample", "CASCADE_IDS"]

ANCHOR = datetime(2026, 7, 20, 12, 0, 0, tzinfo=timezone.utc)
SINK = "+15550100001"
CASCADE_IDS = ["c001", "c002", "c003", "c004", "c005", "c006", "c007", "c008"]


def _number(index: int) -> str:
    return f"+1555010{index:04d}"


def _at(minutes: float) -> str:
    return (ANCHOR + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def _call(call_id: str, caller: int, receiver: int, begin: float, finish: float) -> dict:
    return {
        "call_id": call_id,
        "caller": _number(caller),
        "receiver": _number(receiver),
        "start_time": _at(begin),
        "end_time": _at(finish),
    }


def build_sample(background_calls: int = 120, seed: int = 20260720) -> list[dict]:
    """The planted cascade, its decoys, and deterministic background chatter."""
    cascade = [
        # layer 1 -- straight into the sink
        _call("c001", 2, 1, 0, 2),
        _call("c002", 3, 1, -1, 0.5),
        # layer 2
        _call("c003", 4, 2, -10, -4),
        _call("c004", 5, 2, -2, -0.5),
        _call("c005", 6, 3, -8, -5),
        # layer 3
        _call("c006", 7, 4, -20, -13),
        _call("c007", 8, 5, -9, -6),
        # layer 4
        _call("c008", 9, 7, -30, -22),
    ]

    decoys = [
        # 5 seconds -- excluded by minimal_call_length, nothing else
        _call("d001", 50, 2, -3, -2.917),
        # right numbers, but the gap dwarfs any sane window
        _call("d002", 51, 2, -180, -175),
        # reaches the sink, but hours from the anchor
        _call("d003", 52, 1, -180, -175),
        # points AWAY from the sink: a decoy for up-trees only. Read forwards
        # it is a genuine extra layer, so a down-tree should include it.
        _call("d004", 1, 53, 1, 3),
    ]

    rng = random.Random(seed)
    pool = list(range(2000, 2040))
    background = []
    for index in range(background_calls):
        caller, receiver = rng.sample(pool, 2)
        begin = rng.uniform(-240, 240)
        background.append(
            _call(f"n{index:03d}", caller, receiver, begin, begin + rng.uniform(0.2, 12))
        )

    records = cascade + decoys + background
    records.sort(key=lambda record: record["start_time"])
    return records
