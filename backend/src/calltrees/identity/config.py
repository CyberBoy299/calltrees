"""IdentityConfig: config/identity.json on disk -> what the fetcher needs.

A file of its own for the same reason `scoring.json` is one: the endpoint, the
batch size and above all the KEY NAMES are what you retune while pointing this
at a real directory service, and a file you edit and restart is a much shorter
loop than a redeploy. Comments, `${ENV_VAR}` and the missing-file rule all come
from `configfile.py`.

Why the key names are configuration
-----------------------------------
The same reason `providers.json` pairs each CDR service with its own
`FieldMap`, and the reason it matters more here: an identity service is
whatever a deployment already has. One returns `display_name`, another
`full_name`, a third `subject.label`. Naming them here means re-pointing at a
second service is an edit and a restart.

Everything else the row carried comes through anyway
----------------------------------------------------
Only the keys named below are given a *place* in the card -- the picture, the
headline, the line under it. Every OTHER key in the row becomes a labelled
field, in the order it arrived. That is deliberate: adding a field to what the
service returns must not require a change to this file, to the fetcher, or to
the viewer. "We will supply the data" cannot mean "and then you ship a
release".

Pictures, and the offline rule
------------------------------
The HTML output makes no external requests -- that is a hard constraint of the
environments this runs in, so an `<img src="https://...">` would be a broken
image, every time, on the machine that matters. A photo therefore has to be
carried IN the page: `inline_photos` fetches whatever URL the service gave and
turns it into a `data:` URI at build time. `max_photo_bytes` is the guard that
keeps a forest of 400 numbers from becoming a 200 MB file.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from calltrees import ConfigError

from ..configfile import load_or_disable, read_config_object

__all__ = [
    "IdentityConfig",
    "IdentityConfigLoader",
    "RequestShape",
    "ResponseShape",
    "load_identity_config",
    "load_identity_config_or_disable",
]

logger = logging.getLogger("calltrees.identity")

LABEL = "identity config"


@dataclass(frozen=True)
class RequestShape:
    """How to ask. Either a flat body with one renamed key, or a template.

    `body_template` mirrors the CDR sources' and the scorer's: the exact JSON
    your service expects, with `{{numbers}}` wherever the batch belongs, nested
    to any depth. Set it and `numbers_key` is unused.
    """

    numbers_key: str = "numbers"
    body_template: dict[str, object] | None = None


@dataclass(frozen=True)
class ResponseShape:
    """Where each part of a card is in the answer.

    `list_key` is a dotted path to the array of rows ("data.subjects" walks two
    levels). Only `number_key` is truly required -- a card with nothing but a
    number is still a card. Every key NOT named here becomes a labelled field.
    """

    list_key: str = "results"
    number_key: str = "number"
    display_key: str = "display_name"
    subtitle_key: str = "subtitle"
    photo_key: str = "photo"
    tags_key: str = "tags"
    # Either a list of {label, value} rows or an object of label -> value.
    fields_key: str = "fields"
    note_key: str = "note"

    def placed(self) -> frozenset[str]:
        """The keys that have a home of their own, so the rest can find one."""
        return frozenset({
            self.number_key, self.display_key, self.subtitle_key,
            self.photo_key, self.tags_key, self.fields_key, self.note_key,
        })


@dataclass(frozen=True)
class IdentityConfig:
    """Everything the fetcher needs, and nothing it does not."""

    enabled: bool = False
    url: str = ""
    auth_token: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    # Numbers per request.
    batch_size: int = 100
    # A whole build's worth of numbers, capped. Past this the rest go without
    # cards and are reported as such rather than silently dropped.
    max_numbers: int = 2000
    # Fetch remote pictures and carry them in the page -- see the module
    # docstring. Turn it off and a card keeps everything but its photo.
    inline_photos: bool = True
    max_photo_bytes: int = 512 * 1024
    # What a bare base64 blob is, when the service sends one with no data: URI
    # around it and no Content-Type to read.
    photo_mime: str = "image/jpeg"
    request: RequestShape = field(default_factory=RequestShape)
    response: ResponseShape = field(default_factory=ResponseShape)

    def validate(self) -> None:
        if self.batch_size < 1:
            raise ConfigError("identity config: 'batch_size' must be at least 1")
        if self.max_numbers < 1:
            raise ConfigError("identity config: 'max_numbers' must be at least 1")
        if self.max_photo_bytes < 1:
            raise ConfigError("identity config: 'max_photo_bytes' must be at least 1")
        if not self.response.number_key:
            raise ConfigError(
                "identity config: 'response.number_key' must name the key holding "
                "the phone number -- a card with no number cannot be filed"
            )
        if self.enabled and not self.url:
            raise ConfigError("identity config: 'url' is required when enabled")


class IdentityConfigLoader:
    """Reads and validates config/identity.json."""

    ALLOWED_KEYS = frozenset({
        "enabled", "url", "auth_token", "headers", "timeout_seconds",
        "batch_size", "max_numbers", "inline_photos", "max_photo_bytes",
        "photo_mime", "request", "response", "_comment",
    })

    def load(self, path: str | Path) -> IdentityConfig:
        """A missing file yields a disabled config -- the feature is opt-in."""
        location = Path(path)
        raw = read_config_object(path, label=LABEL, allowed=self.ALLOWED_KEYS)
        if raw is None:
            return IdentityConfig(enabled=False)

        try:
            config = IdentityConfig(
                request=RequestShape(**(raw.pop("request", None) or {})),
                response=ResponseShape(**(raw.pop("response", None) or {})),
                **raw,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{location}: {exc}") from None
        config.validate()
        return config


def load_identity_config(path: str | Path) -> IdentityConfig:
    """Convenience wrapper for the common case."""
    return IdentityConfigLoader().load(path)


def load_identity_config_or_disable(path: str | Path) -> IdentityConfig:
    """Load the config, or complain and turn the feature off.

    Same rule as scores and summaries: a card is a courtesy to the reader, so a
    typo here costs the cards and never the trees.
    """
    return load_or_disable(
        lambda: IdentityConfigLoader().load(path),
        disabled=lambda: IdentityConfig(enabled=False),
        feature="identity cards",
        path=path,
        logger=logger,
        event="identity.config_error",
    )
