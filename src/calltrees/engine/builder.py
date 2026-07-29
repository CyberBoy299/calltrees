"""Breadth-first expansion of call trees.

Why breadth-first
-----------------
The obvious implementation is depth-first: for each node, look up the next
number. Against a remote service that is pathological -- request count scales
with tree SIZE, requests are strictly sequential, and a number appearing on
several branches is fetched once per branch.

Expanding a whole layer at a time turns that into one batched request per
layer, with a cache keyed by number. Requests then scale with max_layers, not
with the size of the result. See sources/remote.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from .domain import Call, TreeNode, TreeParams
from .linking import is_root_call, links, pivot, search_bounds
from .parsing import normalize_number, to_epoch
from .sources.protocol import CallSource

__all__ = ["Forest", "BuildResult", "build_trees"]

Progress = Callable[[str], None]


@dataclass
class Forest:
    """Every tree grown from one seed number."""

    seed: str
    trees: list[TreeNode] = field(default_factory=list)

    def walk(self) -> Iterator[TreeNode]:
        for tree in self.trees:
            yield from tree.walk()

    def size(self) -> int:
        return sum(tree.size() for tree in self.trees)

    def depth(self) -> int:
        return max((tree.depth() for tree in self.trees), default=0)

    def calls(self) -> list[Call]:
        return [node.call for node in self.walk()]

    def as_dict(self) -> dict:
        return {"seed": self.seed, "trees": [tree.as_dict() for tree in self.trees]}


@dataclass
class BuildResult:
    """The forests plus what it took to produce them."""

    forests: list[Forest]
    params: TreeParams
    layers_expanded: int = 0
    truncated_nodes: int = 0
    trees_filtered: int = 0  # dropped by minimal_tree_layers / minimal_tree_width

    def walk(self) -> Iterator[TreeNode]:
        for forest in self.forests:
            yield from forest.walk()

    def size(self) -> int:
        return sum(forest.size() for forest in self.forests)

    def depth(self) -> int:
        return max((forest.depth() for forest in self.forests), default=0)

    def tree_count(self) -> int:
        return sum(len(forest.trees) for forest in self.forests)

    def as_dict(self) -> dict:
        return {
            "meta": {
                "start_time": str(self.params.start_time),
                "end_time": str(self.params.end_time),
                "window": self.params.time_difference_between_calls,
                "max_layers": self.params.max_layers,
                "minimal_call_length": self.params.minimal_call_length,
                "fan_out_limit": self.params.fan_out_limit,
                "minimal_tree_layers": self.params.minimal_tree_layers,
                "minimal_tree_width": self.params.minimal_tree_width,
                "direction": self.params.direction,
                "layers_expanded": self.layers_expanded,
                "truncated_nodes": self.truncated_nodes,
                "trees_filtered": self.trees_filtered,
            },
            "forests": [forest.as_dict() for forest in self.forests],
        }


def build_trees(
    source: CallSource,
    params: TreeParams,
    progress: Progress | None = None,
) -> BuildResult:
    """Grow one forest per seed, one layer at a time.

    Root calls are those touching a seed whose interval overlaps
    [start_time, end_time]. For an up-tree the seed is the sink, so roots are
    calls it received; for a down-tree the seed is the source. A wide range
    surfaces several unrelated roots per seed -- several trees, not one.
    """
    params.validate()
    say = progress or (lambda message: None)

    start = to_epoch(params.start_time)
    end = to_epoch(params.end_time)
    window = float(params.time_difference_between_calls)
    lookup = params.lookup
    since, until = search_bounds(params, start, end)

    circle_list = _unique(normalize_number(n) for n in params.phone_numbers_circle)
    seeds = _unique(normalize_number(n) for n in params.phone_numbers_expansion)
    if not seeds:
        # No explicit seeds: every circle number may root a tree.
        seeds = list(circle_list)
    # Membership includes the seeds, so a seed reappearing deeper in a chain is
    # treated like any circle number rather than filtered out of its own tree.
    circle = set(circle_list) | set(seeds) if circle_list else set()
    excluded = {normalize_number(n) for n in params.phone_numbers_exclude if n}
    say(f"seeding {len(seeds)} number(s), direction {params.direction}")
    if circle:
        say(f"closed circle of {len(circle)} number(s)")
    if excluded:
        say(f"excluding {len(excluded)} number(s)")

    def kept(call: Call) -> bool:
        # Drop any call whose expandable party is on the deny-list, so an
        # excluded number is never a root and never expanded into. With a
        # circle, the same party must also be IN the circle -- the other party
        # is always the number we fetched for, already known to be inside.
        party = pivot(call, params.is_tree_up)
        if party in excluded:
            return False
        return not circle or party in circle

    if circle:
        # Every number a tree can ever contain is known up front, so fetch them
        # all in ONE batched call. The source caches by number, so each later
        # layer is answered from cache: round trips stop scaling with depth.
        prefetch = _unique(seeds + circle_list)
        say(f"circle mode: prefetching all {len(prefetch)} number(s) in one batch")
        seeded = source.fetch(prefetch, lookup, since, until)
    else:
        seeded = source.fetch(seeds, lookup, since, until)
    result = BuildResult(forests=[], params=params)
    frontier: list[tuple[TreeNode, frozenset[str]]] = []

    for seed in seeds:
        roots = sorted(
            c for c in seeded.get(seed, ()) if is_root_call(c, start, end) and kept(c)
        )
        nodes = [TreeNode(call=call, layer=0) for call in roots]
        result.forests.append(Forest(seed=seed, trees=nodes))
        frontier += [(node, frozenset({seed})) for node in nodes]

    say(f"layer 0: {len(frontier)} root call(s)")

    for layer in range(params.max_layers):
        if not frontier:
            break

        # A number already on this branch would form a cycle; stop that branch
        # rather than looping. Other branches may still legitimately use it.
        pending = [
            (node, seen) for node, seen in frontier
            if pivot(node.call, params.is_tree_up) not in seen
        ]
        if not pending:
            break

        pivots = _unique(pivot(node.call, params.is_tree_up) for node, _ in pending)
        found = source.fetch(pivots, lookup, since, until)

        next_frontier: list[tuple[TreeNode, frozenset[str]]] = []
        for node, seen in pending:
            number = pivot(node.call, params.is_tree_up)
            branch_seen = seen | {number}

            candidates = sorted(
                child for child in found.get(number, ())
                if child.call_id != node.call.call_id
                and links(node.call, child, window, params.is_tree_up)
                and kept(child)
            )

            if params.fan_out_limit is not None and len(candidates) > params.fan_out_limit:
                node.truncated = True
                result.truncated_nodes += 1
                candidates = candidates[: params.fan_out_limit]

            for child in candidates:
                child_node = TreeNode(call=child, layer=node.layer + 1)
                node.children.append(child_node)
                next_frontier.append((child_node, branch_seen))

        frontier = next_frontier
        if next_frontier:  # a barren step is not a layer of the tree
            result.layers_expanded = layer + 1
        say(f"layer {layer + 1}: {len(frontier)} call(s) from {len(pivots)} number(s)")

    if result.truncated_nodes:
        say(f"note: {result.truncated_nodes} node(s) hit fan_out_limit"
            f"={params.fan_out_limit} and were truncated")

    _filter_by_shape(result, params, say)
    return result


def _filter_by_shape(result: BuildResult, params: TreeParams, say: Progress) -> None:
    """Drop whole trees that are too shallow or too narrow to be interesting.

    Applied after the forest is grown, not during: a tree's depth and width are
    only known once expansion has finished. Trees go whole -- pruning part of
    one would leave a shape that no longer means what the tree said.

    A seed whose every tree is filtered keeps its (now empty) Forest, so the
    caller can still tell "seed produced nothing that qualified" apart from
    "seed was never asked about".
    """
    if not (params.minimal_tree_layers or params.minimal_tree_width):
        return

    for forest in result.forests:
        kept = [
            tree for tree in forest.trees
            if tree.layers() >= params.minimal_tree_layers
            and tree.width() >= params.minimal_tree_width
        ]
        result.trees_filtered += len(forest.trees) - len(kept)
        forest.trees = kept

    if result.trees_filtered:
        say(f"filtered {result.trees_filtered} tree(s) below "
            f"minimal_tree_layers={params.minimal_tree_layers}, "
            f"minimal_tree_width={params.minimal_tree_width}")


def _unique(values) -> list[str]:
    """Order-preserving dedupe; keeps output stable across runs."""
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out
