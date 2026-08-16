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

**Three states, not two.** A call with no number against it is in one of two
quite different situations, and merging them loses the more urgent one:

  * *unscored* -- the service answered about this call and had no opinion, or
    never mentioned it. Nothing went wrong.
  * *error* -- the request carrying this call FAILED. Nobody has judged it,
    and the reason is a broken endpoint rather than a quiet service.

`failed` carries the ids of the second kind, so a view can paint them in their
own colour instead of the same grey as a call the service simply passed on.
The colours themselves are configuration (`scoring/config.py`): what "we could
not tell you" looks like is a decision about a deployment's palette, not a
constant to be buried here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import fmean
from typing import Any

from .builder import BuildResult

__all__ = [
    "AGGREGATES",
    "DEFAULT_AGGREGATE",
    "DEFAULT_COLORS",
    "CallLogic",
    "ScoreReport",
    "TreeScore",
    "aggregate_scores",
    "apply_scores",
    "explain_tree",
    "plan_scoring",
    "tree_key",
]

# How a tree's one number is derived from the numbers of the calls in it.
#   mean -- the tree's overall character: what the calls in it score on
#           average. The default, because a tree is a body of evidence and its
#           number should describe the body rather than its loudest member.
#   max  -- as high as its highest-scoring call. One notable call cannot be
#           diluted by the ordinary ones around it, which is what you want
#           when the score is flagging something worth opening.
#   sum  -- intensity and size together; inherently favours large trees.
#
# The choice is config, and it is a real one: `mean` ranks a small hot tree
# below a large warm one, `max` does the opposite. Coverage
# (`scored_calls`/`total_calls`) is what stops a mean folded from two of forty
# calls being read as a judgement on the tree.
AGGREGATES = ("mean", "max", "sum")
DEFAULT_AGGREGATE = "mean"

# What the two answerless states look like when nothing overrides them.
#   unscored -- neutral grey: the service was asked and had nothing to say.
#   error    -- deliberately OFF the blue -> amber -> red ramp, so it cannot be
#               misread as a position on the scale. A failed request must not
#               look like a cold score, or like a hot one.
DEFAULT_COLORS = {"unscored": "#898781", "error": "#8e6bb1"}


def tree_key(forest_index: int, tree_index: int) -> str:
    """The stable id of one tree: "<forest>:<tree>", 1-based tree like the views.

    Deliberately the same shape as the first two segments of a `HopGroup.key`,
    so anything holding both keyed by position lines up without translation.
    """
    return f"{forest_index}:{tree_index}"


@dataclass(frozen=True)
class CallLogic:
    """One logic that was applied to a call, and what it scored.

    The structured half of "why". A scoring service that runs named rules can
    say which of them fired on a call and how much each contributed, and that
    is a far better answer than one number: it survives being disagreed with.
    A reader who distrusts a score can see which rule produced it, and a rule
    that fires on everything is visible as such the moment you look at more
    than one call.

    `score` is `None` where a logic fired without a number of its own -- a
    flag rather than a weight. That is not zero, for the same reason an
    unscored tree is not zero, and it is why this is `float | None` and not a
    float with a default.

    `fields` carries whatever else the row held, in arrival order, so a service
    that sends a threshold, a matched value or a rule version loses none of it
    on the way to the screen. Nothing here interprets those.
    """

    name: str
    score: float | None = None
    fields: tuple[tuple[str, str], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "score": self.score,
            "fields": [{"label": label, "value": value} for label, value in self.fields],
        }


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
    # Calls of this tree that went out in a request that failed. Kept apart
    # from the merely unanswered ones so a view can say which it is looking at.
    failed_calls: int = 0
    # The calls behind the number, highest first: (call_id, score). This is
    # what "why is it this?" is answered from -- the fold is arithmetic over
    # exactly these, so showing them IS the explanation.
    contributors: tuple[tuple[str, float], ...] = ()

    @property
    def coverage(self) -> float:
        """Fraction of this tree's calls the service actually scored."""
        return self.scored_calls / self.total_calls if self.total_calls else 0.0

    @property
    def state(self) -> str:
        """"scored", "error", or "unscored" -- see the module docstring.

        A tree with a number is scored even if part of it failed: the number
        is real, and `coverage` is what says how much of the tree is behind it.
        """
        if self.score is not None:
            return "scored"
        return "error" if self.failed_calls else "unscored"

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "seed": self.seed,
            "tree_index": self.tree_index,
            "score": self.score,
            "scored_calls": self.scored_calls,
            "total_calls": self.total_calls,
            "failed_calls": self.failed_calls,
            "state": self.state,
            "contributors": [
                {"call_id": call_id, "score": value}
                for call_id, value in self.contributors
            ],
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
    # Why each call scored what it did, when the service says. Free-form rows
    # (`{"label": ..., "value": ..., "weight": ..., "detail": ...}`), because
    # what a model or a rules engine considers a reason is its own business and
    # this is a pipe, not a schema. Empty unless `response.reasons_key` names
    # where they are -- see scoring/config.py.
    reasons: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # The named rules that were applied to each call, with what each scored --
    # see CallLogic. Kept for every call in the forest that has any, INCLUDING
    # calls the service returned no overall number for: a logic that fired is a
    # fact about the call whether or not anything folded it into a score.
    logics: dict[str, list[CallLogic]] = field(default_factory=dict)
    aggregate: str = DEFAULT_AGGREGATE
    scale_min: float = 0.0
    scale_max: float = 100.0
    # Call ids whose request failed: judged by nobody, for a reason worth
    # showing. Distinct from the ids the service simply had no opinion about.
    failed: list[str] = field(default_factory=list)
    # What the two answerless states are painted. Configuration, carried on the
    # report so the one place that decides a colour is the one place that is
    # read -- see DEFAULT_COLORS.
    colors: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_COLORS))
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

    @property
    def failed_trees(self) -> int:
        return sum(1 for tree in self.trees if tree.state == "error")

    def as_dict(self) -> dict[str, Any]:
        return {
            "trees": [tree.as_dict() for tree in self.trees],
            "calls": self.calls,
            "aggregate": self.aggregate,
            "scale": {"min": self.scale_min, "max": self.scale_max},
            "colors": dict(self.colors),
            "unknown_ids": self.unknown_ids,
            "missing_ids": self.missing_ids,
            "truncated": self.truncated,
            "error": self.error,
            # Omitted when empty, so a build whose scoring went through cleanly
            # carries exactly the payload it always did.
            **({"failed": list(self.failed)} if self.failed else {}),
            **({"reasons": self.reasons} if self.reasons else {}),
            **({"logics": {
                call_id: [logic.as_dict() for logic in rows]
                for call_id, rows in self.logics.items()
            }} if self.logics else {}),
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
    if how == "max":
        return max(scores)
    if how == "sum":
        return float(sum(scores))
    return fmean(scores)


def explain_tree(tree: TreeScore, aggregate: str) -> str:
    """One sentence saying where a tree's number came from.

    Deliberately derived rather than fetched: the fold is arithmetic this
    module performed, so it can always be explained, even by a service that
    sends nothing but numbers. Anything the service says on top of this arrives
    as `ScoreReport.reasons` and is shown beside it.
    """
    if tree.score is None:
        if tree.state == "error":
            return (
                f"No score: the request carrying {tree.failed_calls} of this "
                f"tree's {tree.total_calls} call(s) failed."
            )
        return (
            f"No score: the service returned nothing for any of this tree's "
            f"{tree.total_calls} call(s)."
        )
    how = {
        "mean": "the average score of",
        "max": "the highest score of",
        "sum": "the sum of the scores of",
    }.get(aggregate, "the average score of")
    return (
        f"{tree.score:g} is {how} the {tree.scored_calls} scored call(s) in "
        f"this tree, out of {tree.total_calls}."
    )


def apply_scores(
    result: BuildResult,
    scores: dict[str, float],
    *,
    aggregate: str = DEFAULT_AGGREGATE,
    scale_min: float = 0.0,
    scale_max: float = 100.0,
    truncated: int = 0,
    error: str = "",
    failed: set[str] | frozenset[str] | None = None,
    reasons: dict[str, list[dict[str, Any]]] | None = None,
    logics: dict[str, list[CallLogic]] | None = None,
    colors: dict[str, str] | None = None,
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
    broken = failed or frozenset()

    known: set[str] = set()
    trees: list[TreeScore] = []

    for forest_index, forest in enumerate(result.forests):
        for tree_index, tree in enumerate(forest.trees, start=1):
            found: list[tuple[str, float]] = []
            total = 0
            broke = 0
            for node in tree.walk():
                total += 1
                call_id = node.call.call_id
                known.add(call_id)
                value = scores.get(call_id)
                if value is not None:
                    found.append((call_id, value))
                elif call_id in broken:
                    broke += 1
            trees.append(
                TreeScore(
                    key=tree_key(forest_index, tree_index),
                    seed=forest.seed,
                    tree_index=tree_index,
                    score=aggregate_scores([value for _, value in found], aggregate),
                    scored_calls=len(found),
                    total_calls=total,
                    failed_calls=broke,
                    # Highest first: the fold's own order under the default
                    # aggregate, and the order a reader wants under any of them.
                    contributors=tuple(
                        sorted(found, key=lambda pair: (-pair[1], pair[0]))
                    ),
                )
            )

    # Split what came back into what this forest can use and what it cannot.
    # Keeping only the known ids on the report is what stops a stray score from
    # a wider query reaching a view that would happily render it.
    usable = {call_id: value for call_id, value in scores.items() if call_id in known}
    # Reasons follow their scores exactly: a reason for a call this forest does
    # not hold has nowhere to be shown, and one for a call that came back
    # unscored would be an explanation of a number that does not exist.
    said = {
        call_id: rows
        for call_id, rows in (reasons or {}).items()
        if call_id in usable and rows
    }
    # Logics are kept against the FOREST, not against the scores: a rule that
    # fired is a fact about the call, and a service that reports its rules
    # without folding them into a number is telling us something worth showing
    # rather than something to discard.
    applied = {
        call_id: rows
        for call_id, rows in (logics or {}).items()
        if call_id in known and rows
    }
    return ScoreReport(
        trees=trees,
        calls=usable,
        reasons=said,
        logics=applied,
        aggregate=aggregate,
        scale_min=scale_min,
        scale_max=scale_max,
        unknown_ids=len(scores) - len(usable),
        missing_ids=max(len(known) - len(usable) - truncated, 0),
        truncated=truncated,
        error=error,
        failed=sorted(call_id for call_id in broken if call_id in known),
        colors={**DEFAULT_COLORS, **(colors or {})},
    )
