"""The temporal rules that decide whether two calls belong in the same tree.

This is the analytical core: everything else is fetching, traversal, or
presentation. It is pure and side-effect free so it can be reasoned about and
tested on its own.

The rule
--------
Two calls P (parent) and Q (child) link when they share a number in the right
position and sit close enough in time. For an up-tree:

    Q.receiver == P.caller       # Q reaches the number that placed P
    Q.start <= P.end             # Q is not strictly after P
    P.start - Q.end <= window    # the gap is within the window

The gap goes negative when the calls overlap, so concurrent calls link
naturally -- B relaying to C while still connected to A is exactly the
behaviour a cascade should capture.

Anchoring on starts instead (P.start - Q.start <= window) is ALWAYS the
stricter test, because Q.start <= Q.end. So "link if either anchor is within
the window" reduces exactly to the end-anchored test above; there is no third
case to check.

Down-trees are the mirror image.
"""

from __future__ import annotations

from .models import Call, TreeParams

__all__ = ["links", "pivot", "is_root_call", "search_bounds"]


def links(parent: Call, child: Call, window: float, is_tree_up: bool) -> bool:
    """True when child extends parent one layer further out."""
    if is_tree_up:
        return (
            child.receiver == parent.caller
            and child.start <= parent.end
            and parent.start - child.end <= window
        )
    return (
        child.caller == parent.receiver
        and child.end >= parent.start
        and child.start - parent.end <= window
    )


def pivot(call: Call, is_tree_up: bool) -> str:
    """The number a child call must connect through to extend this one."""
    return call.caller if is_tree_up else call.receiver


def is_root_call(call: Call, start: float, end: float) -> bool:
    """Roots are seed calls whose interval overlaps [start, end].

    A wide range naturally admits several unrelated calls as roots -- several
    trees per seed, not one -- which is exactly the point of a range search.
    """
    return call.start <= end and call.end >= start


def search_bounds(params: TreeParams, start: float, end: float) -> tuple[float, float]:
    """The widest time range any call in the forest can occupy.

    Each expansion step reaches back at most (window + longest call), and the
    call found there may itself have started a full duration earlier. This
    reach is driven by time_difference_between_calls alone -- the search range
    only sets where that reach starts from.

    Computing this ONCE up front is what lets every fetch share identical
    bounds, which in turn makes the per-number cache exact: a number is either
    fetched or it is not, with no partial ranges to merge. That is the
    difference between one request per number and one per branch.
    """
    window = float(params.time_difference_between_calls)
    reach = params.max_layers * (window + params.max_call_duration) + params.max_call_duration
    if params.is_tree_up:
        return start - reach, end
    return start, end + reach
