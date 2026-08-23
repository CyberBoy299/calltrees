"""TranscriptConfig: config/transcripts.json on disk -> what the fetcher needs.

Same file-of-its-own reasoning as `scoring.json` and `identity.json`, and the
same shared reader for comments, `${ENV_VAR}` and the missing-file rule (see
`configfile.py`). What is particular to this one is the shape of a transcript,
so `response` names rather more keys than the others: a speech service answers
with segments, and every engine calls their parts something slightly different.

Two decisions worth stating, because they are not the obvious ones:

**Segment times are offsets, in seconds, from the start of the call.** That is
what engines emit and it is the only form that survives a CDR clock that
disagrees with the audio's. `time_scale` is there for the engines that answer
in milliseconds -- set it to 0.001 and everything below is read in seconds
regardless.

**On demand is a first-class case.** Transcribing a 400-call forest up front is
minutes of waiting for text nobody has asked to read yet, so the per-build
fetch is capped (`max_calls`) and a viewer can ask for ONE call's transcript
whenever a reader opens it. Both paths use the same request shape; the only
difference is how many ids are in it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from calltrees import ConfigError

from ..configfile import load_or_disable, read_config_object

__all__ = [
    "RequestShape",
    "ResponseShape",
    "TranscriptConfig",
    "TranscriptConfigLoader",
    "load_transcript_config",
    "load_transcript_config_or_disable",
]

logger = logging.getLogger("calltrees.transcripts")

LABEL = "transcripts config"


@dataclass(frozen=True)
class RequestShape:
    """How to ask. A flat body with one renamed key, or a template.

    `body_template` takes `{{call_ids}}` wherever the batch belongs, the same
    placeholder the scorer uses -- one convention across every config file.
    """

    ids_key: str = "call_ids"
    body_template: dict[str, object] | None = None


@dataclass(frozen=True)
class ResponseShape:
    """Where each part of a transcript is in the answer.

    `list_key` is a dotted path to the array of transcripts. `segments_key`
    names the array of turns inside one transcript; when a service returns only
    whole text, leave it and set `text_key` -- the transcript then has one
    segment holding everything, which reads perfectly well.

    A third shape sits between those two, and it is the one a lot of telephony
    vendors actually answer in: **one field per side of the call**, each
    holding that side's speech with a marker where the other side takes over
    (`a_text_key` / `b_text_key`, split on `turn_separator`). Set those and the
    two fields are read alternately back into ordinary segments; see
    `client._two_channel`.

    That third shape also comes **a row per turn** rather than a row per call:
    a table of `id, A_speaker_text, B_speaker_text` and, where the service
    measured them, a time column per side (`a_time_key` / `b_time_key`, seconds
    after the call started). Rows sharing an id are one call and are read in
    the order they arrived -- there is no extra switch for it, because a field
    holding one turn splits into one piece and everything downstream is the
    same.
    """

    list_key: str = "results"
    id_key: str = "call_id"
    segments_key: str = "segments"
    text_key: str = "text"
    language_key: str = "language"
    engine_key: str = "engine"
    confidence_key: str = "confidence"
    # Inside one segment.
    segment_start_key: str = "start"
    segment_end_key: str = "end"
    segment_speaker_key: str = "speaker"
    segment_text_key: str = "text"
    segment_confidence_key: str = "confidence"
    # Two channels, one field each. Off unless a_text_key/b_text_key are set,
    # so no existing config changes meaning. `turn_separator` is whatever the
    # service marks a handover with -- "#stop#", "<turn>", "|||"; it is never
    # assumed, because a marker guessed wrong silently merges two people into
    # one turn.
    a_text_key: str = ""
    b_text_key: str = ""
    # When each side spoke, in the same units as everything else here (seconds
    # after the call started, `time_scale` applied). Optional: without them the
    # shape carries no times and the views draw none, which is the truth.
    a_time_key: str = ""
    b_time_key: str = ""
    turn_separator: str = "#stop#"
    # What to label each side with. These are the ENGINE's sides, A and B of a
    # channel pair -- not the call's caller and receiver, which nothing here
    # claims to know; see engine/transcripts.py.
    a_speaker: str = "A"
    b_speaker: str = "B"

    @property
    def two_channel(self) -> bool:
        """True when this service answers with a field per side."""
        return bool(self.a_text_key or self.b_text_key)


@dataclass(frozen=True)
class TranscriptConfig:
    """Everything the fetcher needs, and nothing it does not."""

    enabled: bool = False
    url: str = ""
    auth_token: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    timeout_seconds: float = 60.0
    # Call ids per request. Smaller than the scorer's by default: a transcript
    # is orders of magnitude more text than a number, and a batch that takes a
    # minute holds the whole build open on one request.
    batch_size: int = 25
    # A whole build's worth of calls, capped. Past this the rest go without
    # transcripts and are reported as such -- and can still be fetched one at a
    # time by a reader who opens them.
    max_calls: int = 200
    # Multiply every segment time by this to get seconds. 1 for an engine that
    # answers in seconds, 0.001 for one that answers in milliseconds.
    time_scale: float = 1.0
    request: RequestShape = field(default_factory=RequestShape)
    response: ResponseShape = field(default_factory=ResponseShape)

    def validate(self) -> None:
        if self.batch_size < 1:
            raise ConfigError("transcripts config: 'batch_size' must be at least 1")
        if self.max_calls < 1:
            raise ConfigError("transcripts config: 'max_calls' must be at least 1")
        if self.time_scale <= 0:
            raise ConfigError("transcripts config: 'time_scale' must be positive")
        if not self.response.id_key:
            raise ConfigError(
                "transcripts config: 'response.id_key' must name the key holding "
                "the call id -- a transcript with no call id cannot be filed"
            )
        if self.response.two_channel and not self.response.turn_separator:
            # Without it there is no handover to find, so both fields collapse
            # into one turn each and the conversation is lost -- quietly, which
            # is the worst way to lose it.
            raise ConfigError(
                "transcripts config: 'response.turn_separator' cannot be empty "
                "when 'response.a_text_key' or 'response.b_text_key' is set -- "
                "it is the marker that says where the other side takes over"
            )
        if self.enabled and not self.url:
            raise ConfigError("transcripts config: 'url' is required when enabled")


class TranscriptConfigLoader:
    """Reads and validates config/transcripts.json."""

    ALLOWED_KEYS = frozenset({
        "enabled", "url", "auth_token", "headers", "timeout_seconds",
        "batch_size", "max_calls", "time_scale", "request", "response",
        "_comment",
    })

    def load(self, path: str | Path) -> TranscriptConfig:
        """A missing file yields a disabled config -- the feature is opt-in."""
        location = Path(path)
        raw = read_config_object(path, label=LABEL, allowed=self.ALLOWED_KEYS)
        if raw is None:
            return TranscriptConfig(enabled=False)

        try:
            config = TranscriptConfig(
                request=RequestShape(**(raw.pop("request", None) or {})),
                response=ResponseShape(**(raw.pop("response", None) or {})),
                **raw,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{location}: {exc}") from None
        config.validate()
        return config


def load_transcript_config(path: str | Path) -> TranscriptConfig:
    """Convenience wrapper for the common case."""
    return TranscriptConfigLoader().load(path)


def load_transcript_config_or_disable(path: str | Path) -> TranscriptConfig:
    """Load the config, or complain and turn the feature off."""
    return load_or_disable(
        lambda: TranscriptConfigLoader().load(path),
        disabled=lambda: TranscriptConfig(enabled=False),
        feature="transcripts",
        path=path,
        logger=logger,
        event="transcripts.config_error",
    )
