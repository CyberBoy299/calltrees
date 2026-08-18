"""TranscriptFetcher: call ids in, speech out.

The service half of the speech-to-text feature, split from the engine the way
`scoring/` and `identity/` are: `engine/transcripts.py` decides what to ask and
where an answer belongs, this talks to the network, and the engine never
imports it.

**One shape, two sizes.** A build asks for its calls in batches; a reader who
opens one call asks for that one. Both go through `fetch`, because a request
for one id is a batch of one -- there is no second path to keep correct, and a
service that answers the build answers the reader.

**Nothing is positional.** Every transcript arrives labelled with its own call
id and is filed under it, so a service that returns them shuffled, deduplicated
or short is handled identically -- the same property that makes the scorer safe
to batch.

**A failed fetch is never a failed build**, and never a failed page either: a
transcript that cannot be got costs the reader the words on that call.
"""

from __future__ import annotations

import logging
from typing import Any

from calltrees.engine.transcripts import Transcript, TranscriptSegment

from ..httpjson import post_json
from .config import ResponseShape, TranscriptConfig

__all__ = ["TranscriptFetch", "TranscriptFetcher"]

logger = logging.getLogger("calltrees.transcripts")

_PLACEHOLDER = "{{call_ids}}"


class TranscriptFetch:
    """What came back, and what did not."""

    def __init__(self, items: dict[str, Transcript] | None = None,
                 error: str = "", truncated: int = 0, asked: int = 0):
        self.items = items or {}
        self.error = error
        self.truncated = truncated
        self.asked = asked


class TranscriptFetcher:
    """Fetches a transcript per call id from the configured service."""

    def __init__(self, config: TranscriptConfig):
        self._config = config

    @property
    def config(self) -> TranscriptConfig:
        return self._config

    def available(self) -> bool:
        """True when this deployment can actually transcribe anything."""
        return bool(self._config.enabled and self._config.url)

    def fetch(self, call_ids: list[str], *, cap: bool = True) -> TranscriptFetch:
        """Transcripts for these calls.

        `cap` is what tells a build's sweep from a reader's single request: a
        sweep respects `max_calls` because it is speculative, while a call
        somebody has opened is exactly the one they want and is never the call
        that gets dropped.
        """
        if not call_ids:
            return TranscriptFetch()
        if not self.available():
            return TranscriptFetch(
                error="transcripts are not configured on this server"
            )

        config = self._config
        truncated = max(len(call_ids) - config.max_calls, 0) if cap else 0
        if truncated:
            logger.info(
                "transcribing the first %d of %d call(s)",
                config.max_calls, len(call_ids),
                extra={"event": "transcripts.truncated", "calls": len(call_ids),
                       "max_calls": config.max_calls},
            )
        wanted = call_ids[: config.max_calls] if cap else list(call_ids)
        asked = set(wanted)

        items: dict[str, Transcript] = {}
        failures: list[str] = []
        for start in range(0, len(wanted), config.batch_size):
            batch = wanted[start : start + config.batch_size]
            try:
                items.update(self._one_batch(batch, asked))
            except Exception as exc:  # noqa: BLE001 -- see the module docstring
                logger.warning(
                    "transcript batch failed: %s", exc,
                    extra={"event": "transcripts.batch_error", "calls": len(batch)},
                )
                failures.append(str(exc))

        error = ""
        if failures and not items:
            error = failures[0]
        elif failures:
            error = f"{len(failures)} batch(es) failed: {failures[0]}"
        return TranscriptFetch(items=items, error=error, truncated=truncated,
                               asked=len(wanted))

    # -- internals ---------------------------------------------------------

    def _one_batch(self, batch: list[str], asked: set[str]) -> dict[str, Transcript]:
        body = self._post(self._body(batch))
        found = self._parse(body)
        return {
            call_id: item for call_id, item in found.items() if call_id in asked
        }

    def _body(self, batch: list[str]) -> dict[str, Any]:
        shape = self._config.request
        if shape.body_template is not None:
            return _fill(shape.body_template, batch)
        return {shape.ids_key: list(batch)}

    def _post(self, payload: dict[str, Any]) -> Any:
        config = self._config
        return post_json(
            config.url, payload,
            headers=config.headers,
            auth_token=config.auth_token,
            timeout=config.timeout_seconds,
            logger=logger,
            event="transcripts",
        )

    def _parse(self, body: Any) -> dict[str, Transcript]:
        shape = self._config.response
        rows: list[dict[str, Any]] = []

        if not shape.list_key:
            if not isinstance(body, dict):
                raise RuntimeError(
                    "expected an object mapping call id to transcript, got "
                    f"{type(body).__name__}"
                )
            for call_id, row in body.items():
                if isinstance(row, dict):
                    rows.append({**row, shape.id_key: call_id})
        else:
            found: Any = body
            for step in shape.list_key.split("."):
                if not isinstance(found, dict) or step not in found:
                    keys = ", ".join(sorted(body)) if isinstance(body, dict) else body
                    raise RuntimeError(
                        f"the response has no {shape.list_key!r} -- top-level "
                        f"keys were: {keys!r}"
                    )
                found = found[step]
            if isinstance(found, dict):
                for call_id, row in found.items():
                    if isinstance(row, dict):
                        rows.append({**row, shape.id_key: call_id})
            elif isinstance(found, list):
                rows = [row for row in found if isinstance(row, dict)]
            else:
                raise RuntimeError(
                    f"{shape.list_key!r} holds {type(found).__name__}, not a list"
                )

        items: dict[str, Transcript] = {}
        for row in rows:
            transcript = self._transcript(row, shape)
            if transcript is not None:
                items[transcript.call_id] = transcript
        return items

    def _transcript(
        self, row: dict[str, Any], shape: ResponseShape
    ) -> Transcript | None:
        call_id = row.get(shape.id_key)
        if call_id is None or not str(call_id).strip():
            return None
        segments = self._segments(row, shape)
        if not segments:
            # Nothing was said, or nothing came back. Either way there is no
            # transcript to show, and an empty one would claim the call was
            # silent -- see engine/transcripts.py.
            return None
        return Transcript(
            call_id=str(call_id).strip(),
            segments=segments,
            language=_text(row.get(shape.language_key)),
            engine=_text(row.get(shape.engine_key)),
            confidence=_number(row.get(shape.confidence_key)),
        )

    def _segments(
        self, row: dict[str, Any], shape: ResponseShape
    ) -> tuple[TranscriptSegment, ...]:
        raw = row.get(shape.segments_key)
        scale = self._config.time_scale
        if isinstance(raw, list):
            out = []
            for item in raw:
                if isinstance(item, dict):
                    text = _text(item.get(shape.segment_text_key))
                    if not text:
                        continue
                    start = (_number(item.get(shape.segment_start_key)) or 0.0) * scale
                    end = (_number(item.get(shape.segment_end_key)) or 0.0) * scale
                    out.append(TranscriptSegment(
                        start=start,
                        end=max(end, start),
                        speaker=_text(item.get(shape.segment_speaker_key)),
                        text=text,
                        confidence=_number(item.get(shape.segment_confidence_key)),
                    ))
                elif _text(item):
                    out.append(TranscriptSegment(text=_text(item)))
            return tuple(out)

        if shape.two_channel:
            turns = self._two_channel(row, shape)
            if turns:
                return turns

        # No segments: a service that returns whole text gives one segment
        # holding it, which reads the same and needs no special case anywhere.
        whole = _text(row.get(shape.text_key))
        return (TranscriptSegment(text=whole),) if whole else ()

    def _two_channel(
        self, row: dict[str, Any], shape: ResponseShape
    ) -> tuple[TranscriptSegment, ...]:
        """One field per side of the call, turns marked by a separator.

        A service that does not diarise into timed segments often still knows
        which channel each voice was on, and answers with one field per side.
        Each field holds that side's speech with a marker where the other side
        takes over: the marker in A hands to B, the next one in B hands back to
        A, so the conversation is the two fields read alternately.

            a_text: "are you at the depot #stop# then take the rank"
            b_text: "the gate is shut #stop# on my way"
            ->  A are you at the depot / B the gate is shut
                A then take the rank   / B on my way

        **Split both sides first, then pair by index.** Walking the two strings
        and counting markers as we go would be the obvious way and is wrong: a
        side that says nothing on its turn leaves an empty piece, and dropping
        that piece as we went would shift every later turn onto the other
        speaker -- a transcript that reads perfectly and attributes every line
        to the wrong person. Pairing by index keeps the alignment and lets the
        empties simply not be drawn.

        Uneven fields are normal and need no rule of their own: whoever has
        more pieces keeps speaking after the other has run out, which is what
        the last word in a call looks like.

        There are no times in this shape, so segments carry none. An offset
        invented by dividing the call up evenly would look exactly like one the
        engine measured, and that is not a thing to guess at.
        """
        a_turns = _split_turns(row.get(shape.a_text_key), shape.turn_separator)
        b_turns = _split_turns(row.get(shape.b_text_key), shape.turn_separator)

        out: list[TranscriptSegment] = []
        for index in range(max(len(a_turns), len(b_turns))):
            for turns, speaker in ((a_turns, shape.a_speaker),
                                   (b_turns, shape.b_speaker)):
                said = turns[index] if index < len(turns) else ""
                if said:
                    out.append(TranscriptSegment(speaker=speaker, text=said))
        return tuple(out)


def _text(value: Any) -> str:
    if value is None or isinstance(value, dict | list):
        return ""
    return str(value).strip()


def _split_turns(value: Any, separator: str) -> list[str]:
    """One side's field, cut into its turns.

    Empty pieces are KEPT, as "": a turn where that side said nothing still
    holds its place, and the caller pairs the two sides by index. They are
    dropped at the point of drawing, not here.
    """
    whole = _text(value)
    if not whole:
        return []
    return [piece.strip() for piece in whole.split(separator)]


def _number(value: Any) -> float | None:
    """A number, or None -- and a bool is never a number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _fill(template: Any, batch: list[str]) -> Any:
    """Substitute {{call_ids}} wherever it appears, at any depth."""
    if isinstance(template, str):
        return list(batch) if template == _PLACEHOLDER else template
    if isinstance(template, dict):
        return {key: _fill(value, batch) for key, value in template.items()}
    if isinstance(template, list):
        return [_fill(item, batch) for item in template]
    return template
