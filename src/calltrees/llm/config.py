"""LlmConfig: config/llm.json on disk -> the settings the summariser needs.

Deliberately a file of its own rather than more `CALLTREES_*` variables. The
model, the endpoint, the effort level and the prompt are the things you retune
while using the feature, and a file you can edit and restart is a much shorter
loop than redeploying with new environment variables. It borrows the registry's
`${ENV_VAR}` interpolation so tokens stay out of the file and the file can be
committed or mounted.

**A missing file means the feature is off.** That is the outermost of the
feature's switches: no llm.json, no summaries, no dependency needed, and
nothing about it appears in the UI. `"enabled": false` in the file does the
same thing without deleting it.

**A broken file also means the feature is off, not a broken service.** This is
where it parts company with the registry, which is fatal on a bad file because
the service cannot work without providers. Summaries are an experimental
commentary on a forest: an unset variable or a typo here must cost you the
commentary and nothing else. `load()` still raises so callers can validate
deliberately; `load_llm_config_or_disable()` is what the app uses.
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

__all__ = [
    "DEFAULT_SYSTEM_PROMPT",
    "LlmConfig",
    "LlmConfigLoader",
    "load_llm_config",
    "load_llm_config_or_disable",
]

logger = logging.getLogger("calltrees.llm")

_ENV_TOKEN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

# The identification is free text, so the prompt's whole job is to say what may
# be inferred from it and what may not. The hard rules are the counting ones:
# an analyst reading "3 taxi drivers" will act on that number.
DEFAULT_SYSTEM_PROMPT = """\
You summarise one hop of a phone-call tree in a single short sentence.

You are given a party and the parties they reached in one step. Each party has
a phone number and an optional free-text identification, which may contain a
name, a role, an employer, an area, a family relationship, or several at once.

Write one sentence per hop, in the style of:
  "John called 3 taxi drivers and his brother"
  "Dimitry called 2 of his workers and his boss"
  "+15550100003 was called by 4 numbers with no identification"

Rules:
- Group the parties reached by what their identifications have in common
  (role, employer, area, relationship) and count each group.
- Counts must be exact. Every party given must be accounted for exactly once.
- Use only what the identifications say. Never guess a role, a relationship or
  an employer that is not written there, and never infer one from a phone
  number. If an identification is absent or says nothing useful, describe those
  parties as unidentified rather than inventing something.
- Relationship words like "his brother" are only allowed when the
  identification states the relationship. Whose relationship it is must be
  clear from the text, not assumed.
- Name the party by its identification when it has one, otherwise its number.
- One sentence. No preamble, no trailing commentary, no markdown.
"""


@dataclass(frozen=True)
class LlmConfig:
    """Everything the summariser needs, and nothing it does not."""

    enabled: bool = False
    model: str = "claude-opus-5"
    # Effort trades thinking depth against latency and spend. A hop summary is
    # a short grouping-and-counting task, so "low" is the sensible default;
    # raise it if your identifications need more untangling than that.
    effort: str = "low"
    max_tokens: int = 4096
    # Hops per request. They are batched because a forest has many hops and one
    # request each would be slow and expensive; too large a batch dilutes each
    # sentence, so this is the knob for that trade.
    batch_size: int = 12
    # A whole build's worth of hops, capped. Past this the rest go unsummarised
    # and are reported as such rather than silently dropped.
    max_hops: int = 120
    timeout_seconds: float = 120.0
    # Where to reach the API. Set base_url to an Anthropic-compatible gateway
    # when this deployment cannot reach api.anthropic.com directly -- which is
    # the normal case on the networks this tool runs on.
    api_key: str = ""
    auth_token: str = ""
    base_url: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    extra_instructions: str = ""
    headers: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if self.batch_size < 1:
            raise ConfigError("llm config: 'batch_size' must be at least 1")
        if self.max_hops < 1:
            raise ConfigError("llm config: 'max_hops' must be at least 1")
        if not self.model:
            raise ConfigError("llm config: 'model' must not be empty")


class LlmConfigLoader:
    """Reads and validates config/llm.json."""

    ALLOWED_KEYS = frozenset({
        "enabled", "model", "effort", "max_tokens", "batch_size", "max_hops",
        "timeout_seconds", "api_key", "auth_token", "base_url", "system_prompt",
        "extra_instructions", "headers", "_comment",
    })

    def load(self, path: str | Path) -> LlmConfig:
        """A missing file yields a disabled config -- the feature is opt-in."""
        location = Path(path)
        if not location.exists():
            return LlmConfig(enabled=False)

        try:
            raw = json.loads(location.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{location} is not valid JSON: {exc}") from None
        if not isinstance(raw, dict):
            raise ConfigError(f"{location} must be a JSON object")

        unknown = set(raw) - self.ALLOWED_KEYS
        if unknown:
            raise ConfigError(
                f"{location} has unknown key(s): {', '.join(sorted(unknown))}"
            )

        raw.pop("_comment", None)
        try:
            config = LlmConfig(**self._expand(raw))
        except TypeError as exc:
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
                        f"llm config references ${{{name}}} but that variable is not set"
                    )
                return found

            return _ENV_TOKEN.sub(replace, value)
        if isinstance(value, dict):
            return {key: self._expand(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._expand(item) for item in value]
        return value


def load_llm_config(path: str | Path) -> LlmConfig:
    """Convenience wrapper for the common case."""
    return LlmConfigLoader().load(path)


def load_llm_config_or_disable(path: str | Path) -> LlmConfig:
    """Load the config, or complain and turn the feature off.

    This is what the composition root uses, and it is the one place the
    registry's rule is deliberately NOT followed. A malformed `providers.json`
    is fatal because without it the service cannot do the job it exists for. A
    malformed `llm.json` is not: summaries are an experimental commentary on a
    forest, so a typo or an unset variable here must cost you the commentary,
    never the ability to build trees at all.

    The error is logged at ERROR with the reason, so a deployment that meant to
    have summaries finds out immediately rather than wondering why the checkbox
    never appeared.
    """
    try:
        return LlmConfigLoader().load(path)
    except ConfigError as exc:
        logger.error(
            "layer summaries are disabled: %s", exc,
            extra={"event": "llm.config_error", "path": str(path)},
        )
        return LlmConfig(enabled=False)
