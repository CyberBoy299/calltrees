"""Reading one optional JSON config file, once.

Four features are configured by a file of their own -- layer summaries, tree
scores, identity cards, transcripts -- and every one of them wants the same
five things from it:

  * a missing file means the feature is off, not an error;
  * `${ENV_VAR}` anywhere in a string is substituted at load, so a token stays
    out of a file that can be committed or mounted;
  * any key starting with `_comment` is prose for whoever edits the file and is
    stripped at every depth, so a comment can never be mistaken for a typo;
  * an unknown key IS a typo, and is reported rather than ignored -- a
    misspelled setting that silently does nothing is the worst kind;
  * a BROKEN file costs its feature and nothing else. Only `providers.json` is
    fatal, because without providers there is no service to run.

They were four copies of that before this module existed. The odd one out is
the registry (`registry/loader.py`), which does not belong here: it is not
optional, its failure is fatal, and its shape is a list of providers rather
than one settings object.

`label` is how the file names itself in an error ("scoring config"), so a
message says which of the four went wrong without the reader guessing from a
path.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, TypeVar

from calltrees import ConfigError

__all__ = ["expand_env", "load_or_disable", "read_config_object", "without_comments"]

_ENV_TOKEN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

T = TypeVar("T")


def read_config_object(
    path: str | Path, *, label: str, allowed: Iterable[str]
) -> dict[str, Any] | None:
    """The file as a plain dict, ready to build a config from -- or None.

    None means the file is not there, which every one of these features reads
    as "off". Everything else raises `ConfigError`: unreadable JSON, a
    top-level array, an unknown key, an `${ENV_VAR}` nobody set.
    """
    location = Path(path)
    if not location.exists():
        return None

    try:
        raw = json.loads(location.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{location} is not valid JSON: {exc}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{location} must be a JSON object")

    # Comments go first, so a commented key is never reported as unknown.
    raw = without_comments(raw)
    unknown = set(raw) - set(allowed)
    if unknown:
        raise ConfigError(
            f"{location} has unknown key(s): {', '.join(sorted(unknown))}"
        )
    expanded = expand_env(raw, label=label)
    assert isinstance(expanded, dict)   # a dict in, a dict out
    return expanded


def without_comments(value: Any) -> Any:
    """Drop every `_comment*` key, at any depth. Prose is not configuration."""
    if isinstance(value, dict):
        return {
            key: without_comments(item)
            for key, item in value.items()
            if not key.startswith("_comment")
        }
    if isinstance(value, list):
        return [without_comments(item) for item in value]
    return value


def expand_env(value: Any, *, label: str) -> Any:
    """Recursively substitute ${ENV_VAR} in string values.

    An unset variable is an error rather than an empty string: a config that
    quietly resolved a token to "" would send unauthenticated requests and read
    as a service that started rejecting us.
    """
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            found = os.environ.get(name)
            if found is None:
                raise ConfigError(
                    f"{label} references ${{{name}}} but that variable is not set"
                )
            return found

        return _ENV_TOKEN.sub(replace, value)
    if isinstance(value, dict):
        return {key: expand_env(item, label=label) for key, item in value.items()}
    if isinstance(value, list):
        return [expand_env(item, label=label) for item in value]
    return value


def load_or_disable(
    load: Callable[[], T],
    *,
    disabled: Callable[[], T],
    feature: str,
    path: str | Path,
    logger: logging.Logger,
    event: str,
) -> T:
    """Load a feature's config, or complain loudly and turn the feature off.

    The deliberate departure from the registry's rule, in one place: anything
    that can only stop an OPTIONAL feature must only stop that feature. The
    reason is logged at ERROR so a deployment that meant to have the feature
    finds out immediately, instead of wondering why the control never appeared.
    """
    try:
        return load()
    except ConfigError as exc:
        logger.error(
            "%s is disabled: %s", feature, exc,
            extra={"event": event, "path": str(path)},
        )
        return disabled()
