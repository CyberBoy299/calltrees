"""Assemble a CallSource from resolved configuration.

The one place file-vs-http source wiring lives, called by the service for
every build. Stdlib only, like the rest of the core -- this module composes
existing pieces, it introduces no new dependency.
"""

from __future__ import annotations

from collections.abc import Callable

from .config import AppConfig
from .errors import ConfigError
from .parsing import load_calls
from .sources import (
    AdaptiveLimiter,
    CallSource,
    LocalCallSource,
    RemoteCallSource,
    http_json_fetcher,
)

__all__ = ["make_source"]

Progress = Callable[[str], None]


def make_source(
    config: AppConfig,
    progress: Progress | None = None,
    limiter: AdaptiveLimiter | None = None,
) -> CallSource:
    """Build the CallSource an AppConfig describes.

    `type == "file"` loads a local export into a LocalCallSource, reporting any
    rejected rows through `progress`. `type == "http"` wires an
    http_json_fetcher (payload keys from the SourceConfig) into a
    RemoteCallSource with an adaptive limiter.

    Pass `limiter` to share pacing across several sources hitting the same
    provider (the service does this per registry preset, so concurrent builds
    respect one combined rate); otherwise each source paces itself.
    """
    say = progress or (lambda message: None)

    if config.source.type == "file":
        path = config.source.path
        if not path:
            raise ConfigError("source type 'file' needs a 'path'")
        report = load_calls(path, config.fields, config.params.minimal_call_length)
        say(f"loaded {config.source.path}: {report.summary()}")
        for error in report.errors[:5]:
            say(f"  rejected: {error}")
        if len(report.errors) > 5:
            say(f"  ... and {len(report.errors) - 5} more")
        return LocalCallSource(report.calls)

    source = config.source
    if not source.url:
        raise ConfigError("source type 'http' needs a 'url'")
    fetcher = http_json_fetcher(
        source.url,
        headers=source.headers,
        timeout=source.timeout,
        numbers_key=source.numbers_key,
        role_key=source.role_key,
        role_values=source.role_values,
        since_key=source.since_key,
        until_key=source.until_key,
        records_key=source.records_key,
        body_template=source.body_template,
        time_format=source.time_format,
        records_path=source.records_path,
        exclude=config.params.phone_numbers_exclude,
        circle=config.params.phone_numbers_circle,
        min_call_length=config.params.minimal_call_length,
    )
    return RemoteCallSource(
        fetcher,
        fields=config.fields,
        minimal_call_length=config.params.minimal_call_length,
        chunk_size=source.chunk_size,
        max_workers=source.max_workers,
        max_retries=source.max_retries,
        limiter=limiter
        or AdaptiveLimiter(start_rate=source.start_rate, max_rate=source.max_rate),
        progress=say,
    )
