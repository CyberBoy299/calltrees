"""ScoringConfig: config/scoring.json on disk -> what the scorer needs.

A file of its own rather than more `CALLTREES_*` variables, for the same
reason `llm.json` is one: the endpoint, the batch size, the key names and the
aggregation are what you retune while pointing this at a real service, and a
file you edit and restart is a much shorter loop than a redeploy. It borrows
the registry's `${ENV_VAR}` interpolation so tokens stay out of the file.

**A missing file means the feature is off**, and `"enabled": false` does the
same without deleting it. **A broken file also means the feature is off, not a
broken service** -- scoring is a commentary on a forest, exactly like layer
summaries, so a typo here must cost the commentary and nothing else. `load()`
still raises so callers can validate deliberately; `load_scoring_config_or_
disable()` is what the composition root uses.

Why the key names are configuration
-----------------------------------
The same reason `providers.json` pairs each CDR service with its own
`FieldMap`: in-house services return the same information under whatever key
names they were built with, and re-pointing this at a second scoring service
should be an edit and a restart, not a patch. So the request's id key and the
response's id/score keys are all named here, `body_template` handles a service
whose body is nested rather than flat, and `list_key` accepts a dotted path or
an empty string for a service that answers with a bare id -> score object.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from calltrees import ConfigError
from calltrees.engine.scores import AGGREGATES, DEFAULT_AGGREGATE, DEFAULT_COLORS

from ..configfile import load_or_disable, read_config_object

__all__ = [
    "RequestShape",
    "ResponseShape",
    "ScoringConfig",
    "ScoringConfigLoader",
    "load_scoring_config",
    "load_scoring_config_or_disable",
]

logger = logging.getLogger("calltrees.scoring")

LABEL = "scoring config"
_HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")


@dataclass(frozen=True)
class RequestShape:
    """How to ask. Either a flat body with one renamed key, or a template.

    `body_template` mirrors the CDR sources': the exact JSON your service
    expects, with `{{call_ids}}` wherever the batch of ids belongs, nested to
    any depth. Set it and `ids_key` is unused.
    """

    ids_key: str = "call_ids"
    body_template: dict[str, Any] | None = None


@dataclass(frozen=True)
class ResponseShape:
    """Where the scores are in the answer.

    `list_key` is a dotted path to the array of results ("data.scores" walks
    two levels). Set it to "" when the service answers with a bare object
    mapping call id to score, which several internal services do -- then
    `id_key` and `score_key` are unused.

    `reasons_key` is optional and off by default: name it and whatever each
    row carries under that key travels through to the viewer as the WHY behind
    the number. Nothing here interprets it -- a string, a list of strings, a
    list of `{label, value, weight, detail}` rows, or an object of label ->
    value all arrive intact, because what counts as a reason belongs to the
    service that computed one. A bare id -> score object has no room for
    reasons, so this needs `list_key` set.

    `logics_key` is the structured version of the same question, and the one
    to reach for when your scorer runs NAMED RULES: name the key holding the
    list of logics applied to that call, and `logic_name_key` /
    `logic_score_key` name what each one is called and what it scored. A
    logic without a number of its own is a flag rather than a weight, and
    stays `None` rather than becoming zero. Any other key inside a logic --
    a threshold, a matched value, a rule version -- comes through as a
    labelled field, so nothing a service sends is lost on the way to the
    screen. Also accepts a bare object mapping name -> score.
    """

    list_key: str = "results"
    id_key: str = "call_id"
    score_key: str = "score"
    reasons_key: str = ""
    logics_key: str = ""
    logic_name_key: str = "logic"
    logic_score_key: str = "score"


# A build can carry a package id, and a scoring service can want it anywhere:
# in the path, in a header, in the body. One placeholder covers all three --
# the same `{{...}}` spelling every other config file here uses.
PACKAGE_PLACEHOLDER = "{{package_id}}"


@dataclass(frozen=True)
class ScoringConfig:
    """Everything the scorer needs, and nothing it does not."""

    enabled: bool = False
    url: str = ""
    # Sent as `Authorization: Bearer <token>` when set. Anything less ordinary
    # goes in `headers` instead.
    auth_token: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    # Call ids per request. Batching is what makes this one round trip per few
    # hundred calls instead of one per call; too large a batch and a slow
    # service holds the whole build open on one request.
    batch_size: int = 200
    # A whole build's worth of calls, capped. Past this the rest go unscored
    # and are reported as such rather than silently dropped.
    max_calls: int = 5000
    # How a tree's one number comes from its calls' -- see engine/scores.py.
    aggregate: str = DEFAULT_AGGREGATE
    # The ends of the gradient. Fixed rather than taken from the data: a colour
    # that means "worst in this build" changes meaning between two builds, and
    # the whole point of colouring by score is that red means the same thing
    # every time you look at it. Scores outside the range are clamped.
    scale_min: float = 0.0
    scale_max: float = 100.0
    # What a call with no number against it is painted. Two states, and they
    # are NOT the same thing: `unscored` is a service that answered and had no
    # opinion; `error` is a request that failed, so nobody has judged the call
    # at all. Both default off the gradient (see engine/scores.DEFAULT_COLORS)
    # and both are configurable, because which colour a deployment reads as
    # "we could not tell you" is a decision about its palette.
    colors: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_COLORS))
    request: RequestShape = field(default_factory=RequestShape)
    response: ResponseShape = field(default_factory=ResponseShape)

    @property
    def wants_package_id(self) -> bool:
        """Whether this service's request is incomplete without a package id.

        Asked rather than assumed, so a deployment whose scorer has no notion
        of a package never sees the field and never has to supply one. Where
        the placeholder IS used, a build without a package id is refused with
        a sentence instead of sending `{{package_id}}` to a real service and
        getting back something unhelpful.
        """
        parts: list[str] = [self.url, *self.headers.values()]
        if self.request.body_template is not None:
            parts.append(json.dumps(self.request.body_template))
        return any(PACKAGE_PLACEHOLDER in part for part in parts)

    def validate(self) -> None:
        if self.batch_size < 1:
            raise ConfigError("scoring config: 'batch_size' must be at least 1")
        if self.max_calls < 1:
            raise ConfigError("scoring config: 'max_calls' must be at least 1")
        if self.aggregate not in AGGREGATES:
            raise ConfigError(
                f"scoring config: 'aggregate' must be one of "
                f"{', '.join(AGGREGATES)} (got {self.aggregate!r})"
            )
        if self.scale_max <= self.scale_min:
            raise ConfigError(
                "scoring config: 'scale.max' must be greater than 'scale.min'"
            )
        if self.enabled and not self.url:
            raise ConfigError("scoring config: 'url' is required when enabled")
        unknown = set(self.colors) - set(DEFAULT_COLORS)
        if unknown:
            raise ConfigError(
                f"scoring config: 'colors' takes only "
                f"{', '.join(sorted(DEFAULT_COLORS))} (got {', '.join(sorted(unknown))})"
            )
        for name, value in self.colors.items():
            # These end up inside a style attribute in the viewer, so "looks
            # like a colour" is checked here rather than trusted there. It also
            # catches the ordinary typo -- "grey" renders as nothing at all.
            if not _HEX_COLOR.fullmatch(str(value)):
                raise ConfigError(
                    f"scoring config: colors.{name} must be a hex colour like "
                    f"'#8e6bb1' (got {value!r})"
                )


class ScoringConfigLoader:
    """Reads and validates config/scoring.json."""

    ALLOWED_KEYS = frozenset({
        "enabled", "url", "auth_token", "headers", "timeout_seconds",
        "batch_size", "max_calls", "aggregate", "scale", "colors",
        "request", "response", "_comment",
    })
    SCALE_KEYS = frozenset({"min", "max"})

    def load(self, path: str | Path) -> ScoringConfig:
        """A missing file yields a disabled config -- the feature is opt-in.

        Comments, unknown keys and `${ENV_VAR}` are all handled by
        `configfile.read_config_object`; what is left here is this file's own
        shape -- the nested `scale`, `colors`, `request` and `response`.
        """
        location = Path(path)
        expanded = read_config_object(path, label=LABEL, allowed=self.ALLOWED_KEYS)
        if expanded is None:
            return ScoringConfig(enabled=False)

        scale = expanded.pop("scale", None) or {}
        if not isinstance(scale, dict):
            raise ConfigError(f"{location}: 'scale' must be an object")
        if set(scale) - self.SCALE_KEYS:
            raise ConfigError(f"{location}: 'scale' takes only 'min' and 'max'")

        colors = expanded.pop("colors", None) or {}
        if not isinstance(colors, dict):
            raise ConfigError(f"{location}: 'colors' must be an object")

        try:
            config = ScoringConfig(
                request=RequestShape(**(expanded.pop("request", None) or {})),
                response=ResponseShape(**(expanded.pop("response", None) or {})),
                scale_min=float(scale.get("min", 0.0)),
                scale_max=float(scale.get("max", 100.0)),
                colors={**DEFAULT_COLORS, **colors},
                **expanded,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{location}: {exc}") from None
        config.validate()
        return config


def load_scoring_config(path: str | Path) -> ScoringConfig:
    """Convenience wrapper for the common case."""
    return ScoringConfigLoader().load(path)


def load_scoring_config_or_disable(path: str | Path) -> ScoringConfig:
    """Load the config, or complain and turn the feature off.

    What the composition root uses, and the same deliberate departure from the
    registry's rule that `llm.json` makes: a malformed `providers.json` is
    fatal because without it the service cannot do its job at all, while a
    malformed `scoring.json` costs you the scores and nothing else. The reason
    is logged at ERROR so a deployment that meant to have scoring finds out
    immediately instead of wondering why no tree has a colour.
    """
    return load_or_disable(
        lambda: ScoringConfigLoader().load(path),
        disabled=lambda: ScoringConfig(enabled=False),
        feature="tree scoring",
        path=path,
        logger=logger,
        event="scoring.config_error",
    )
