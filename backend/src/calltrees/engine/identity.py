"""Who a number belongs to, as a card the views can lay out.

The *pure* half of the identity feature, in the same split as `scores.py` and
`summary.py`: it decides which numbers are worth asking about and files the
answers under them, and it does no fetching and no I/O. Standard library only.

Why a card and not a name
-------------------------
A call already carries an *identification* -- free text a provider put on the
party (`caller_name` on the wire; see the domain). That text is all a CDR feed
can be expected to know, and it is the wrong size for the question a reader
actually has, which is "who am I looking at?". A card answers that: a picture,
a display name, a line of context, some tags, and however many labelled fields
the source wants to send. The views can then show a party as a *thing* rather
than as eleven digits.

So the shape here is deliberately open. `fields` is a list of label/value pairs
in the order the service sent them, and anything the response carried that the
config did not name lands in it. Adding a field to what an identity service
returns must not require a change here, or in the viewer, or in the config --
otherwise "we will supply the data" turns into a release.

Two rules it shares with scores
-------------------------------
**A number is not a position.** The same number appears in many calls, in many
trees, under two seeds; there is one card for it and every view reads the same
one. Cards are therefore keyed by number and nothing else.

**The service answers about numbers, not about our request.** Cards for
numbers this forest does not hold are dropped rather than trusted, and numbers
we asked about that never came back simply have no card -- which every view
must already cope with, because identity is optional everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .builder import BuildResult

__all__ = [
    "IdentityBook",
    "IdentityCard",
    "apply_identities",
    "plan_identities",
]


@dataclass(frozen=True)
class IdentityCard:
    """One party, as much as anyone told us about it.

    Every field is optional. A card with nothing but a number is still a card
    -- it says "we asked, and this is all there is", which is different from
    never having asked.
    """

    number: str
    display: str = ""
    subtitle: str = ""
    # A data: URI, or "". Never a remote URL: the HTML output makes no external
    # requests, so a picture is either carried in the page or is not shown.
    photo: str = ""
    tags: tuple[str, ...] = ()
    # Labelled rows, in the order the service sent them.
    fields: tuple[tuple[str, str], ...] = ()
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "display": self.display,
            "subtitle": self.subtitle,
            "photo": self.photo,
            "tags": list(self.tags),
            "fields": [{"label": label, "value": value} for label, value in self.fields],
            "note": self.note,
        }


@dataclass
class IdentityBook:
    """Every card this build has, and what the fetching did not manage.

    Attached to a `BuildResult` after the build, the way scores and summaries
    are: the builder has no opinion about who anyone is.
    """

    cards: dict[str, IdentityCard] = field(default_factory=dict)
    # Numbers we asked about. `asked - len(cards)` is what nobody knew.
    asked: int = 0
    # Cards for numbers that are not in this forest -- counted, not kept.
    unknown_numbers: int = 0
    # Numbers never sent because the build had more of them than the cap allows.
    truncated: int = 0
    error: str = ""

    @property
    def missing_numbers(self) -> int:
        return max(self.asked - len(self.cards) - self.truncated, 0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "cards": {number: card.as_dict() for number, card in self.cards.items()},
            "asked": self.asked,
            "unknown_numbers": self.unknown_numbers,
            "missing_numbers": self.missing_numbers,
            "truncated": self.truncated,
            "error": self.error,
        }


def plan_identities(result: BuildResult) -> list[str]:
    """Every distinct number in the forest, in reading order.

    Both parties of every call, because a view shows both. Reading order for
    the same reason `plan_scoring` uses it: a truncated request then drops the
    tail of the forest rather than an arbitrary scatter of it, and two runs of
    one build ask the same questions in the same order.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    for node in result.walk():
        for number in (node.call.caller, node.call.receiver):
            if number and number not in seen:
                seen.add(number)
                ordered.append(number)
    return ordered


def apply_identities(
    result: BuildResult,
    cards: dict[str, IdentityCard],
    *,
    asked: int = 0,
    truncated: int = 0,
    error: str = "",
) -> IdentityBook:
    """Keep the cards this forest can actually show, and count the rest."""
    known = set(plan_identities(result))
    usable = {number: card for number, card in cards.items() if number in known}
    return IdentityBook(
        cards=usable,
        asked=asked or len(known),
        unknown_numbers=len(cards) - len(usable),
        truncated=truncated,
        error=error,
    )
