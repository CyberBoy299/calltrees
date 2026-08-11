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

One call, one node
------------------
Within a seed, a call is materialised exactly once. Reaching it a second time
records the extra link (TreeNode.also_links_to) instead of growing a second
copy of it and everything beneath it. That gives two things at once: no call
is ever shown twice, and nothing that was really there is thrown away.

Trees are then the connected components of what has been built, so two roots
end up in the same tree when their branches meet -- or when the roots
themselves sit within the window of each other, which is the seed doing one
thing rather than several. See _group_into_trees.

Expansion never walks UP to find a call's other parents; it only ever links
calls already reached from a seed. Hunting parents would have no natural stop.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .domain import Call, Tree, TreeNode, TreeParams
from .linking import is_root_call, links, pivot, search_bounds
from .parsing import normalize_number, to_epoch
from .sources.protocol import CallSource

if TYPE_CHECKING:  # scores.py imports BuildResult; the arrow only points one way
    from .scores import ScoreReport

__all__ = ["Forest", "BuildResult", "build_trees"]

Progress = Callable[[str], None]


@dataclass
class Forest:
    """Every tree grown from one seed number.

    Trees within a forest are disjoint: no call appears in two of them, and
    none appears twice in one. Two seeds are analysed independently, so the
    same call may legitimately show up under each -- each seed's forest is
    meant to be readable on its own.
    """

    seed: str
    trees: list[Tree] = field(default_factory=list)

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
    cross_links: int = 0     # links to a call already in the tree, kept as a note
    roots_merged: int = 0    # root calls folded into a tree that already existed
    # Optional per-hop sentences, keyed by HopGroup.key -- see engine/summary.py
    # for the keys and llm/ for what writes them. Attached after the build by
    # the service, never produced here: the builder has no opinion about them
    # and the engine takes no dependency on whatever wrote them. Empty unless a
    # build asked for summaries and the deployment has them configured.
    summaries: dict[str, str] = field(default_factory=dict)
    # Optional per-tree scores from an external scoring service -- see
    # engine/scores.py for the fold and scoring/ for what fetches them. Like
    # summaries: attached after the build by the service, never produced here,
    # and None unless a build asked for scores and the deployment has them
    # configured. None rather than an empty report, because "not asked" and
    # "asked, nothing came back" are different things a view must not conflate.
    scores: ScoreReport | None = None

    def walk(self) -> Iterator[TreeNode]:
        for forest in self.forests:
            yield from forest.walk()

    def size(self) -> int:
        return sum(forest.size() for forest in self.forests)

    def depth(self) -> int:
        return max((forest.depth() for forest in self.forests), default=0)

    def tree_count(self) -> int:
        return sum(len(forest.trees) for forest in self.forests)

    def root_count(self) -> int:
        return sum(len(tree.roots) for forest in self.forests for tree in forest.trees)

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
                "cross_links": self.cross_links,
                "roots_merged": self.roots_merged,
            },
            "forests": [forest.as_dict() for forest in self.forests],
            # Omitted entirely when there are none, so every existing consumer
            # of this payload sees exactly the shape it saw before.
            **({"summaries": self.summaries} if self.summaries else {}),
            **({"scores": self.scores.as_dict()} if self.scores else {}),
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
    surfaces several roots per seed, which become several trees only where
    they are genuinely separate -- roots within the window of each other, or
    whose branches meet, are one tree.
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
    # One node per call, per seed. Registry and grouping are per forest, so
    # seeds stay independently readable; the frontier stays global, so a layer
    # is still one batched fetch however many seeds are in play.
    registries: list[dict[str, TreeNode]] = []
    roots_by_seed: list[list[TreeNode]] = []
    frontier: list[tuple[TreeNode, int]] = []

    for index, seed in enumerate(seeds):
        registry: dict[str, TreeNode] = {}
        roots: list[TreeNode] = []
        for call in sorted(
            c for c in seeded.get(seed, ()) if is_root_call(c, start, end) and kept(c)
        ):
            if call.call_id in registry:
                continue
            node = TreeNode(call=call, layer=0)
            registry[call.call_id] = node
            roots.append(node)
        registries.append(registry)
        roots_by_seed.append(roots)
        result.forests.append(Forest(seed=seed))
        frontier += [(node, index) for node in roots]

    say(f"layer 0: {len(frontier)} root call(s)")

    for layer in range(params.max_layers):
        if not frontier:
            break

        pivots = _unique(pivot(node.call, params.is_tree_up) for node, _ in frontier)
        found = source.fetch(pivots, lookup, since, until)

        next_frontier: list[tuple[TreeNode, int]] = []
        for node, index in frontier:
            registry = registries[index]
            number = pivot(node.call, params.is_tree_up)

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

            taken: set[str] = set()   # this node's own children, for repeated rows
            for child in candidates:
                if child.call_id in taken:
                    continue
                seen = registry.get(child.call_id)
                if seen is not None:
                    # Already somewhere in this forest. One call, one node:
                    # note the second link and leave the node where it is,
                    # rather than growing a duplicate of it and its subtree.
                    # Grouping later fuses the two into a single tree.
                    if child.call_id not in node.also_links_to:
                        node.also_links_to.append(child.call_id)
                        result.cross_links += 1
                    continue
                child_node = TreeNode(call=child, layer=node.layer + 1)
                registry[child.call_id] = child_node
                node.children.append(child_node)
                taken.add(child.call_id)
                next_frontier.append((child_node, index))

        frontier = next_frontier
        if next_frontier:  # a barren step is not a layer of the tree
            result.layers_expanded = layer + 1
        say(f"layer {layer + 1}: {len(frontier)} call(s) from {len(pivots)} number(s)")

    if result.truncated_nodes:
        say(f"note: {result.truncated_nodes} node(s) hit fan_out_limit"
            f"={params.fan_out_limit} and were truncated")

    for forest, roots, registry in zip(
        result.forests, roots_by_seed, registries, strict=True
    ):
        forest.trees = _group_into_trees(roots, registry.values(), window)
        result.roots_merged += len(roots) - len(forest.trees)

    if result.cross_links:
        say(f"note: {result.cross_links} call(s) link from more than one parent; "
            f"each is kept once and its trees joined")
    if result.roots_merged:
        say(f"merged {result.roots_merged} root call(s) into trees already growing")

    _filter_by_shape(result, params, say)
    for tree in (t for f in result.forests for t in f.trees):
        _mark_repeats(tree)
    return result


def _group_into_trees(
    roots: list[TreeNode], nodes: Iterable[TreeNode], window: float
) -> list[Tree]:
    """Connected components of the built graph, one Tree each.

    Two things join roots. Their branches meeting is one: a call reached from
    two parents is a single node, so everything above it is a single tree.
    Sitting within the window of each other is the other: consecutive calls
    that close together are one episode, and splitting them into a tree apiece
    would call them unrelated when the linking rule says otherwise.

    Roots are chained on a running end rather than pairwise, so one long call
    that swallows the next still holds the group together.
    """
    if not roots:
        return []

    every = list(nodes)
    parent: dict[str, str] = {node.call.call_id: node.call.call_id for node in every}

    def find(call_id: str) -> str:
        while parent[call_id] != call_id:
            parent[call_id] = parent[parent[call_id]]   # halve the path as we go
            call_id = parent[call_id]
        return call_id

    def union(left: str, right: str) -> None:
        left, right = find(left), find(right)
        if left != right:
            parent[left] = right

    for node in every:
        for child in node.children:
            union(node.call.call_id, child.call.call_id)
        for target in node.also_links_to:
            union(node.call.call_id, target)

    ordered = sorted(roots, key=lambda node: node.call)
    reach = ordered[0].call.end
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if current.call.start - reach <= window:
            union(previous.call.call_id, current.call.call_id)
            reach = max(reach, current.call.end)
        else:
            reach = current.call.end   # a new episode starts here

    grouped: dict[str, Tree] = {}
    for node in ordered:   # already chronological, so roots stay in order
        grouped.setdefault(find(node.call.call_id), Tree()).roots.append(node)
    return list(grouped.values())


def _mark_repeats(tree: Tree) -> None:
    """Number the calls between each ordered pair inside one tree.

    Two people talking several times in one episode is one relationship seen
    repeatedly, not several unrelated events -- so the calls sit in the same
    tree and each says which of the run it is. Counted per tree: the same pair
    in a different tree is a different episode and starts again at 1.
    """
    pairs: dict[tuple[str, str], list[TreeNode]] = {}
    for node in tree.walk():
        pairs.setdefault((node.call.caller, node.call.receiver), []).append(node)

    for run in pairs.values():
        if len(run) < 2:
            continue
        run.sort(key=lambda node: node.call)
        for position, node in enumerate(run, 1):
            node.repeat_index = position
            node.repeat_count = len(run)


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
