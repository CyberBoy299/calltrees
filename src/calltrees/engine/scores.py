"""What to ask the scoring service about, and where each answer belongs.

This is the *pure* half of the tree-scoring feature, in the same split as
`engine/summary.py`: it decides which call ids are worth sending and folds the
answers back into per-tree numbers, and it does no scoring and no I/O. Standard
library only, no network -- so the engine keeps its rule that the analytical
core can be tested without touching a file or a socket, and so the folding can
be tested without a scoring service in the room.

Two properties of this data make the fold less obvious than it looks, and both
of them are the reason this module exists rather than a dict comprehension at
the call site:

**A call id is not a position.** Seeds are analysed independently -- see
`Forest` -- so the same call legitimately appears under two different seeds. A
score arriving for that id belongs to *every* place the call sits, not the
first one found. Fanning out is the whole point of `apply_scores`.

**The service answers about call ids, not about our request.** It may return
ids we never asked about (a batch endpoint serving several callers, a wider
query than ours, a bug), and it may omit ids we did ask about. Ids we did not
ask about are dropped rather than trusted: a score attached to a call that is
not in this forest would silently change a tree's number. Ids that never came
back leave their calls unscored, and unscored is a state a tree is allowed to
be in -- it is reported, not guessed at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import fmean
from typing import Any

from .builder import BuildResult

__all__ = [
    "AGGREGATES",
    "DEFAULT_AGGREGATE",
    "ScoreReport",
    "TreeScore",
    "aggregate_scores",
    "apply_scores",
    "plan_scoring",
    "tree_key",
]

# How a tree's one number is derived from the numbers of the calls in it.
#   max  -- the tree is as interesting as its most interesting call. One high
#           call cannot be diluted by the ordinary ones around it, which is
#           what you want when the score flags something worth opening.
#   mean -- the tree's overall character rather than its extreme.
#   sum  -- intensity and size together; inherently favours large trees.
AGGREGATES = ("max", "mean", "sum")
DEFAULT_AGGREGATE = "max"


def tree_key(forest_index: int, tree_index: int) -> str:
    """The stable id of one tree: "<forest>:<tree>", 1-based tree like the views.

    Deliberately the same shape as the first two segments of a `HopGroup.key`,
    so anything holding both keyed by position lines up without translation.
    """
    return f"{forest_index}:{tree_index}"


@dataclass(frozen=True)
class TreeScore:
    """One tree's score, and how much of the tree it was computed from.

    `score` is None when nothing in the tree came back scored. That is not zero
    and must never be rendered as zero: zero is a score the service gave, None
    is a question it did not answer, and sorting or colouring them the same way
    would put an unanswered tree at the bottom of a list as though it had been
    judged and found uninteresting.

    `scored_calls` / `total_calls` are carried so a view can say "from 3 of 40
    calls" -- a score computed from a twelfth of a tree deserves to be read
    with that in mind.
    """

    key: str
    seed: str
    tree_index: int
    score: float | None
    scored_calls: int
    total_calls: int

    @property
    def coverage(self) -> float:
        """Fraction of this tree's calls the service actually scored."""
        return self.scored_calls / self.total_calls if self.total_calls else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "seed": self.seed,
            "tree_index": self.tree_index,
            "score": self.score,
            "scored_calls": self.scored_calls,
            "total_calls": self.total_calls,
        }


@dataclass
class ScoreReport:
    """Every tree's score, the calls behind them, and what went wrong.

    Attached to a `BuildResult` after the build, the way summaries are: the
    builder has no opinion about scores and the engine takes no dependency on
    whatever fetched them.
    """

    trees: list[TreeScore] = field(default_factory=list)
    calls: dict[str, float] = field(default_factory=dict)
    aggregate: str = DEFAULT_AGGREGATE
    scale_min: float = 0.0
    scale_max: float = 100.0
    # Ids the service answered that this forest knows nothing about. Counted
    # rather than ignored: a non-zero number here means the request and the
    # response disagree about what was asked, which is worth seeing before you
    # trust the scores that did land.
    unknown_ids: int = 0
    # Ids we asked about and never got back.
    missing_ids: int = 0
    # Calls never sent because the build had more of them than the cap allows.
    truncated: int = 0
    error: str = ""

    @property
    def scored_trees(self) -> int:
        return sum(1 for tree in self.trees if tree.score is not None)

    def as_dict(self) -> dict[str, Any]:
        return {
            "trees": [tree.as_dict() for tree in self.trees],
            "calls": self.calls,
            "aggregate": self.aggregate,
            "scale": {"min": self.scale_min, "max": self.scale_max},
            "unknown_ids": self.unknown_ids,
            "missing_ids": self.missing_ids,
            "truncated": self.truncated,
            "error": self.error,
        }


def plan_scoring(result: BuildResult) -> list[str]:
    """Every distinct call id in the forest, in reading order.

    Distinct because a call reached under two seeds is one call and one
    question -- asking twice would double the request for nothing. Reading
    order rather than a set's order so a truncated request drops the tail of
    the forest rather than an arbitrary scatter of it, and so two runs of the
    same build send the same batches.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    for forest in result.forests:
        for tree in forest.trees:
            for node in tree.walk():
                call_id = node.call.call_id
                if call_id not in seen:
                    seen.add(call_id)
                    ordered.append(call_id)
    return ordered


def aggregate_scores(scores: list[float], how: str) -> float | None:
    """Fold one tree's call scores into one number. Empty means unscored."""
    if not scores:
        return None
    if how == "mean":
        return fmean(scores)
    if how == "sum":
        return float(sum(scores))
    return max(scores)


def apply_scores(
    result: BuildResult,
    scores: dict[str, float],
    *,
    aggregate: str = DEFAULT_AGGREGATE,
    scale_min: float = 0.0,
    scale_max: float = 100.0,
    truncated: int = 0,
    error: str = "",
) -> ScoreReport:
    """Fan per-call scores out to every tree they touch, and fold each tree.

    `scores` is what the service said, keyed by call id and flat -- it has no
    idea which tree anything belongs to, and it may hold ids from a request
    that spanned several trees at once, which is the normal case since batching
    ignores tree boundaries entirely. Reattaching them is this function's job:
    each tree collects the scores of the calls actually in it, so a call
    present in two trees contributes to both and a score for a call in neither
    contributes to nothing.
    """
    if aggregate not in AGGREGATES:
        aggregate = DEFAULT_AGGREGATE

    known: set[str] = set()
    trees: list[TreeScore] = []

    for forest_index, forest in enumerate(result.forests):
        for tree_index, tree in enumerate(forest.trees, start=1):
            found: list[float] = []
            total = 0
            for node in tree.walk():
                total += 1
                call_id = node.call.call_id
                known.add(call_id)
                value = scores.get(call_id)
                if value is not None:
                    found.append(value)
            trees.append(
                TreeScore(
                    key=tree_key(forest_index, tree_index),
                    seed=forest.seed,
                    tree_index=tree_index,
                    score=aggregate_scores(found, aggregate),
                    scored_calls=len(found),
                    total_calls=total,
                )
            )

    # Split what came back into what this forest can use and what it cannot.
    # Keeping only the known ids on the report is what stops a stray score from
    # a wider query reaching a view that would happily render it.
    usable = {call_id: value for call_id, value in scores.items() if call_id in known}
    return ScoreReport(
        trees=trees,
        calls=usable,
        aggregate=aggregate,
        scale_min=scale_min,
        scale_max=scale_max,
        unknown_ids=len(scores) - len(usable),
        missing_ids=max(len(known) - len(usable) - truncated, 0),
        truncated=truncated,
        error=error,
    )
