"""What there is to summarise, and where each sentence belongs.

This module is the *pure* half of the layer-summary feature: it turns a
`BuildResult` into the facts a summariser needs, and does no summarising. No
network, no model, standard library only -- so the engine keeps its rule that
the analytical core can be tested without touching a file or a socket, and so
the grouping can be tested independently of whatever writes the prose.

The unit is a **hop**, not a layer in the flat sense. A tree layer holds calls
belonging to several different callers, and "Dimitry called 2 of his workers"
is only true of one of them -- so the group is one *expanding party* and the
parties it reached in a single step. Hops are labelled with the layer they
expand into, which is what lets a reader see them tier by tier.

Direction decides who is expanding. Down a tree, a parent call A->B is extended
by calls B made, so B is the party and the sentence reads "B called ...". Up a
tree, A->B is extended by calls made *to* A, so A is the party and the sentence
reads "... called A". `HopGroup.outbound` says which, because the two need
different prose and only the caller knows which way the tree grew.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .builder import BuildResult
from .domain import TreeNode

__all__ = ["Party", "HopGroup", "plan_hops", "MAX_PARTIES"]

# One hop is a sentence, and a sentence cannot honestly summarise a hundred
# parties. Past this the group is truncated and `omitted` records how many were
# left out, so the sentence can say "and 40 others" rather than quietly lying.
MAX_PARTIES = 24


@dataclass(frozen=True)
class Party:
    """One end of a call: the number, and whatever the source calls it."""

    number: str
    identification: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"number": self.number, "identification": self.identification}


@dataclass
class HopGroup:
    """One expanding party and everyone it reached in a single step."""

    key: str                     # stable id: "<forest>:<tree>:<layer>:<number>"
    seed: str
    tree_index: int              # 1-based, matching what the views label
    layer: int                   # the layer the reached calls sit in
    outbound: bool               # True: the party called them. False: they called it.
    party: Party
    reached: list[Party] = field(default_factory=list)
    omitted: int = 0             # parties past MAX_PARTIES, counted not listed

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "seed": self.seed,
            "tree_index": self.tree_index,
            "layer": self.layer,
            "outbound": self.outbound,
            "party": self.party.as_dict(),
            "reached": [p.as_dict() for p in self.reached],
            "omitted": self.omitted,
        }


def _caller(node: TreeNode) -> Party:
    return Party(node.call.caller, node.call.caller_name)


def _receiver(node: TreeNode) -> Party:
    return Party(node.call.receiver, node.call.receiver_name)


def plan_hops(result: BuildResult) -> list[HopGroup]:
    """Every hop worth a sentence, in reading order (seed, tree, then layer).

    A tree's root calls are a hop too -- the seed reaching, or being reached by,
    whoever the episode started with -- so layer 0 is not a special case for the
    reader even though it has no parent node in the structure.
    """
    down = result.params.direction == "down"
    hops: list[HopGroup] = []

    for forest_index, forest in enumerate(result.forests):
        for tree_index, tree in enumerate(forest.trees, start=1):
            prefix = f"{forest_index}:{tree_index}"

            # Layer 0: the seed and its root calls. Down-trees start from the
            # seed outwards, so the far end is the receiver; up-trees converge
            # on it, so the far end is the caller.
            if tree.roots:
                hops.append(
                    _group(
                        key=f"{prefix}:0:{forest.seed}",
                        seed=forest.seed,
                        tree_index=tree_index,
                        layer=0,
                        outbound=down,
                        party=Party(forest.seed),
                        reached=[(_receiver if down else _caller)(r) for r in tree.roots],
                    )
                )

            for node in _walk(tree.roots):
                if not node.children:
                    continue
                # The party that got expanded is the one the next hop is filed
                # under: the receiver going down, the caller coming up.
                party = (_receiver if down else _caller)(node)
                hops.append(
                    _group(
                        key=f"{prefix}:{node.layer + 1}:{party.number}",
                        seed=forest.seed,
                        tree_index=tree_index,
                        layer=node.layer + 1,
                        outbound=down,
                        party=party,
                        reached=[
                            (_receiver if down else _caller)(c) for c in node.children
                        ],
                    )
                )

    return hops


def _group(*, key: str, seed: str, tree_index: int, layer: int, outbound: bool,
           party: Party, reached: list[Party]) -> HopGroup:
    """Build one group, deduplicating and capping the parties it reached.

    The same number reached twice in one hop is one relationship, not two --
    counting it twice would make "called 3 drivers" wrong.
    """
    unique: list[Party] = []
    seen: set[str] = set()
    for item in reached:
        if item.number in seen:
            continue
        seen.add(item.number)
        unique.append(item)

    omitted = max(len(unique) - MAX_PARTIES, 0)
    return HopGroup(
        key=key, seed=seed, tree_index=tree_index, layer=layer, outbound=outbound,
        party=party, reached=unique[:MAX_PARTIES], omitted=omitted,
    )


def _walk(roots: list[TreeNode]) -> Iterator[TreeNode]:
    """Every node under these roots, parents before children."""
    stack = list(reversed(roots))
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))
