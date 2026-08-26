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
        """One answer, one transcript per call -- in every language it holds.

        A service that transcribes and also translates answers ONE request with
        an array per language, identically shaped. So each configured language
        is read with the same keys from its own array, and the results are
        joined per call: the first language configured is the primary one and
        the rest ride along as its alternates, which is why a single-language
        config produces exactly the payload it always did.

        A language whose array is missing costs that language and nothing else.
        A service can reasonably answer in one language and not the other for a
        given batch, and failing the batch over it would cost the reader the
        words they DO have. Only an answer with none of the configured arrays
        in it is an error, because then the response is not the shape the
        config describes.
        """
        shape = self._config.response
        if not shape.languages:
            return self._one_language(body, shape.list_key, "")

        found: dict[str, Transcript] = {}
        complaints: list[str] = []
        for entry in shape.languages:
            try:
                items = self._one_language(
                    body, entry.list_key, entry.language, entry.label
                )
            except RuntimeError as exc:
                logger.info(
                    "no %s transcripts in this answer: %s", entry.language, exc,
                    extra={"event": "transcripts.language_missing",
                           "language": entry.language,
                           "list_key": entry.list_key},
                )
                complaints.append(str(exc))
                continue
            for call_id, transcript in items.items():
                found[call_id] = (
                    found[call_id].with_alternate(transcript)
                    if call_id in found else transcript
                )
        if not found and complaints:
            raise RuntimeError(complaints[0])
        return found

    def _one_language(
        self, body: Any, list_key: str, language: str, label: str = ""
    ) -> dict[str, Transcript]:
        shape = self._config.response
        rows: list[dict[str, Any]] = []

        if not list_key:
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
            for step in list_key.split("."):
                if not isinstance(found, dict) or step not in found:
                    keys = ", ".join(sorted(body)) if isinstance(body, dict) else body
                    raise RuntimeError(
                        f"the response has no {list_key!r} -- top-level "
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
                    f"{list_key!r} holds {type(found).__name__}, not a list"
                )

        # Rows that share a call id are ONE call, read in arrival order.
        #
        # A service that answers a row per call sends each id once and this
        # changes nothing for it. A service that answers a row per TURN --
        # id, what A said, what B said, and when each of them said it -- sends
        # the same id on every line of the conversation, and those lines are
        # the conversation. Keying straight into a dict would have kept the
        # last row of each call and thrown the rest away without a word, which
        # is the shape of data loss this package exists to avoid.
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            call_id = _text(row.get(shape.id_key))
            if call_id:
                grouped.setdefault(call_id, []).append(row)

        items: dict[str, Transcript] = {}
        for call_id, group in grouped.items():
            transcript = self._transcript(call_id, group, shape, language, label)
            if transcript is not None:
                items[call_id] = transcript
        return items

    def _transcript(
        self, call_id: str, group: list[dict[str, Any]], shape: ResponseShape,
        language: str = "", label: str = "",
    ) -> Transcript | None:
        segments: tuple[TranscriptSegment, ...] = ()
        for row in group:
            segments += self._segments(row, shape)
        if not segments:
            # Nothing was said, or nothing came back. Either way there is no
            # transcript to show, and an empty one would claim the call was
            # silent -- see engine/transcripts.py.
            return None
        # One call has one language, one engine and one confidence however many
        # rows carried it, so the first row that names each of them wins.
        return Transcript(
            call_id=call_id,
            segments=segments,
            # The configured language names the array this row came out of, so
            # it is the one that is certainly right about which array it was.
            language=language or _first(group, shape.language_key),
            label=label,
            engine=_first(group, shape.engine_key),
            confidence=_first_number(group, shape.confidence_key),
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
                    start = _scaled(item.get(shape.segment_start_key), scale)
                    end = _scaled(item.get(shape.segment_end_key), scale)
                    if start is not None and end is not None:
                        end = max(end, start)
                    who = _text(item.get(shape.segment_speaker_key))
                    out.append(TranscriptSegment(
                        start=start,
                        end=end if end is not None else start,
                        speaker=who,
                        party=shape.party_of(who),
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

        **A row per turn is the same shape, one line at a time.** A service can
        send this as a table -- a call id, what A said, what B said -- with one
        row per exchange instead of one row per call; the rows are then grouped
        by their id in `_parse` and read in the order they arrived. Nothing here
        changes for it: a field holding a single turn simply splits into one
        piece.

        Times are optional and are the service's, never ours: name
        `a_time_key` / `b_time_key` and each side's turn carries the seconds
        after the call started that it was said. Without them the segments have
        no times at all -- an offset invented by dividing the call up evenly
        would look exactly like one the engine measured, and that is not a
        thing to guess at. Where a field holds several turns the time belongs
        to the first of them, because that is the only one it was measured
        against.
        """
        a_turns = _split_turns(row.get(shape.a_text_key), shape.turn_separator)
        b_turns = _split_turns(row.get(shape.b_text_key), shape.turn_separator)
        scale = self._config.time_scale
        a_at = _scaled(row.get(shape.a_time_key), scale) if shape.a_time_key else None
        b_at = _scaled(row.get(shape.b_time_key), scale) if shape.b_time_key else None

        sides = [(a_turns, shape.a_speaker, a_at), (b_turns, shape.b_speaker, b_at)]
        # A first, unless the two times say otherwise. The comparison is only
        # ever between the two halves of ONE row -- rows keep the order the
        # service sent them, since re-sorting the whole conversation would be
        # second-guessing the only party that heard it.
        if a_at is not None and b_at is not None and b_at < a_at:
            sides.reverse()

        out: list[TranscriptSegment] = []
        for index in range(max(len(a_turns), len(b_turns))):
            for turns, speaker, at in sides:
                said = turns[index] if index < len(turns) else ""
                if said:
                    when = at if index == 0 else None
                    out.append(TranscriptSegment(
                        start=when, end=when, speaker=speaker,
                        party=shape.party_of(speaker), text=said,
                    ))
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
    """A number, or None -- and a bool is never a number.

    A numeric string counts: a table exported as CSV, or read out of a
    spreadsheet, sends "12.5" and means 12.5.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _scaled(value: Any, scale: float) -> float | None:
    """A time in the service's units, in seconds -- or None where it gave none.

    None rather than 0.0, all the way to the screen: see engine/transcripts.py.
    """
    found = _number(value)
    return None if found is None else found * scale


def _first(group: list[dict[str, Any]], key: str) -> str:
    """The first non-empty value for `key` across one call's rows."""
    for row in group:
        found = _text(row.get(key))
        if found:
            return found
    return ""


def _first_number(group: list[dict[str, Any]], key: str) -> float | None:
    for row in group:
        found = _number(row.get(key))
        if found is not None:
            return found
    return None


def _fill(template: Any, batch: list[str]) -> Any:
    """Substitute {{call_ids}} wherever it appears, at any depth."""
    if isinstance(template, str):
        return list(batch) if template == _PLACEHOLDER else template
    if isinstance(template, dict):
        return {key: _fill(value, batch) for key, value in template.items()}
    if isinstance(template, list):
        return [_fill(item, batch) for item in template]
    return template
