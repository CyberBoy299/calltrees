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
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from calltrees import ConfigError
from calltrees.engine.scores import AGGREGATES, DEFAULT_AGGREGATE

__all__ = [
    "RequestShape",
    "ResponseShape",
    "ScoringConfig",
    "ScoringConfigLoader",
    "load_scoring_config",
    "load_scoring_config_or_disable",
]

logger = logging.getLogger("calltrees.scoring")

_ENV_TOKEN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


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
    """

    list_key: str = "results"
    id_key: str = "call_id"
    score_key: str = "score"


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
    request: RequestShape = field(default_factory=RequestShape)
    response: ResponseShape = field(default_factory=ResponseShape)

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


class ScoringConfigLoader:
    """Reads and validates config/scoring.json."""

    ALLOWED_KEYS = frozenset({
        "enabled", "url", "auth_token", "headers", "timeout_seconds",
        "batch_size", "max_calls", "aggregate", "scale", "request", "response",
        "_comment",
    })
    SCALE_KEYS = frozenset({"min", "max"})

    def load(self, path: str | Path) -> ScoringConfig:
        """A missing file yields a disabled config -- the feature is opt-in."""
        location = Path(path)
        if not location.exists():
            return ScoringConfig(enabled=False)

        try:
            raw = json.loads(location.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{location} is not valid JSON: {exc}") from None
        if not isinstance(raw, dict):
            raise ConfigError(f"{location} must be a JSON object")

        # A config file people are expected to edit needs room to explain
        # itself, including inside `request` and `response`. Any key starting
        # with `_comment` is prose for the reader, stripped at every depth
        # before anything is validated -- so a comment is never a typo.
        raw = _without_comments(raw)

        unknown = set(raw) - self.ALLOWED_KEYS
        if unknown:
            raise ConfigError(
                f"{location} has unknown key(s): {', '.join(sorted(unknown))}"
            )

        expanded = self._expand(raw)

        scale = expanded.pop("scale", None) or {}
        if not isinstance(scale, dict):
            raise ConfigError(f"{location}: 'scale' must be an object")
        if set(scale) - self.SCALE_KEYS:
            raise ConfigError(f"{location}: 'scale' takes only 'min' and 'max'")

        try:
            config = ScoringConfig(
                request=RequestShape(**(expanded.pop("request", None) or {})),
                response=ResponseShape(**(expanded.pop("response", None) or {})),
                scale_min=float(scale.get("min", 0.0)),
                scale_max=float(scale.get("max", 100.0)),
                **expanded,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{location}: {exc}") from None
        config.validate()
        return config

    def _expand(self, value: Any) -> Any:
        """Recursively substitute ${ENV_VAR} in string values."""
        if isinstance(value, str):

            def replace(match: re.Match[str]) -> str:
                name = match.group(1)
                found = os.environ.get(name)
                if found is None:
                    raise ConfigError(
                        f"scoring config references ${{{name}}} but that "
                        f"variable is not set"
                    )
                return found

            return _ENV_TOKEN.sub(replace, value)
        if isinstance(value, dict):
            return {key: self._expand(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._expand(item) for item in value]
        return value


def _without_comments(value: Any) -> Any:
    """Drop every `_comment*` key, at any depth. Prose is not configuration."""
    if isinstance(value, dict):
        return {
            key: _without_comments(item)
            for key, item in value.items()
            if not key.startswith("_comment")
        }
    if isinstance(value, list):
        return [_without_comments(item) for item in value]
    return value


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
    try:
        return ScoringConfigLoader().load(path)
    except ConfigError as exc:
        logger.error(
            "tree scoring is disabled: %s", exc,
            extra={"event": "scoring.config_error", "path": str(path)},
        )
        return ScoringConfig(enabled=False)
