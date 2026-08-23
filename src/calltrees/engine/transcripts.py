"""What was said on a call, as segments a view can read down.

The *pure* half of the speech-to-text feature, in the same split as
`scores.py`, `identity.py` and `summary.py`: it decides which calls are worth
asking about and files the answers under them, and it does no transcribing,
no fetching and no I/O. Standard library only.

What a transcript is here
-------------------------
A list of **segments**: a stretch of speech, when it happened, and who was
speaking. `start` and `end` are OFFSETS IN SECONDS FROM THE START OF THE CALL,
not epochs -- that is what every speech engine emits, and it is also the only
form that survives a CDR whose clock disagrees with the audio's. A view that
wants a wall-clock time adds the call's own start, which it has. They are None
where the service gave no time, which is a different thing from zero.

`speaker` is whatever the engine labelled the turn: "A"/"B", "caller", a
diarisation id, a name. It is never assumed to be one of two, because a
conference bridge is not, and never mapped onto the call's parties here -- a
mapping the engine did not make is a guess, and a guess about who said what is
the worst kind to make silently. A view may offer it as a colour; it must not
present it as fact the tool established.

Everything is optional
----------------------
A service that returns only `text` gives a transcript with one segment and no
speaker, which reads perfectly well. A call nobody transcribed simply has no
entry -- there is no empty transcript, because "nothing was said" and "nobody
listened" are different, and only the second one is true here.

Growing after the build
-----------------------
Unlike scores and identities, this book is expected to GROW: a viewer looking
at one call can ask for that call's transcript long after the build finished,
and `TranscriptBook.add` is where it lands. That is why fetching is per call id
and never positional.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .builder import BuildResult

__all__ = [
    "Transcript",
    "TranscriptBook",
    "TranscriptSegment",
    "apply_transcripts",
    "plan_transcripts",
]


@dataclass(frozen=True)
class TranscriptSegment:
    """One stretch of speech. Offsets are seconds from the start of the call.

    `start` and `end` are None where the service gave no time, and None is not
    zero: a shape that carries no times at all -- one whole field per side of
    the call, say -- would otherwise have every turn claiming it happened at
    0:00, which is a measurement nobody made. A view draws the offset it has and
    nothing where it has none.
    """

    start: float | None = None
    end: float | None = None
    speaker: str = ""
    text: str = ""
    # The engine's own confidence in this stretch, 0..1, or None where it does
    # not say. None is not zero: a view must not draw "did not say" as "sure it
    # is wrong".
    confidence: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "speaker": self.speaker,
            "text": self.text,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Transcript:
    """One call's speech, as the engine returned it."""

    call_id: str
    segments: tuple[TranscriptSegment, ...] = ()
    language: str = ""
    engine: str = ""
    confidence: float | None = None

    @property
    def text(self) -> str:
        """The whole transcript as one run of prose, for search and for copying."""
        return " ".join(segment.text for segment in self.segments if segment.text)

    def as_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "language": self.language,
            "engine": self.engine,
            "confidence": self.confidence,
            "segments": [segment.as_dict() for segment in self.segments],
        }


@dataclass
class TranscriptBook:
    """Every transcript this build has, and what the fetching did not manage."""

    items: dict[str, Transcript] = field(default_factory=dict)
    asked: int = 0
    # Transcripts for calls that are not in this forest -- counted, not kept.
    unknown_ids: int = 0
    truncated: int = 0
    error: str = ""

    @property
    def missing_ids(self) -> int:
        return max(self.asked - len(self.items) - self.truncated, 0)

    def add(self, transcript: Transcript) -> None:
        """File one transcript fetched after the build -- see the module docstring."""
        self.items[transcript.call_id] = transcript

    def as_dict(self) -> dict[str, Any]:
        return {
            "items": {
                call_id: transcript.as_dict()
                for call_id, transcript in self.items.items()
            },
            "asked": self.asked,
            "unknown_ids": self.unknown_ids,
            "missing_ids": self.missing_ids,
            "truncated": self.truncated,
            "error": self.error,
        }


def plan_transcripts(result: BuildResult) -> list[str]:
    """Every distinct call id in the forest, in reading order.

    The same list `plan_scoring` produces and for the same reasons -- a call
    reached under two seeds is one call and one question, and reading order
    makes a truncated request drop the tail rather than a scatter.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    for node in result.walk():
        call_id = node.call.call_id
        if call_id not in seen:
            seen.add(call_id)
            ordered.append(call_id)
    return ordered


def apply_transcripts(
    result: BuildResult,
    items: dict[str, Transcript],
    *,
    asked: int = 0,
    truncated: int = 0,
    error: str = "",
) -> TranscriptBook:
    """Keep the transcripts this forest can actually show, and count the rest."""
    known = set(plan_transcripts(result))
    usable = {
        call_id: transcript
        for call_id, transcript in items.items()
        if call_id in known
    }
    return TranscriptBook(
        items=usable,
        asked=asked or len(known),
        unknown_ids=len(items) - len(usable),
        truncated=truncated,
        error=error,
    )
