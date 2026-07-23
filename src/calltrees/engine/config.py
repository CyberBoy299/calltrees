"""Resolved configuration: what to build, from where, reading which keys.

An AppConfig is assembled by the service (from a registry preset or an ad-hoc
request) and handed to `make_source` / `build_trees`. It is pure data plus
validation -- no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import ConfigError
from .models import FieldMap, TreeParams

__all__ = ["SourceConfig", "AppConfig"]


@dataclass(frozen=True)
class SourceConfig:
    """Where records come from.

    type "file" reads a local export; type "http" posts batches to a service.
    Credentials belong in the environment or in headers supplied here -- never
    committed. See docs/service.md.
    """

    type: str = "file"
    path: str | None = None
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    chunk_size: int = 50
    max_workers: int = 4
    max_retries: int = 6
    timeout: float = 30.0
    start_rate: float = 2.0
    max_rate: float = 25.0
    # payload shape, so a service with different key names needs no code change
    numbers_key: str = "numbers"
    role_key: str = "role"
    role_values: tuple[str, str] = ("receiver", "caller")
    since_key: str = "start_after"
    until_key: str = "start_before"
    records_key: str = "records"
    # For services whose body is more than a flat object: a full JSON template
    # with ${numbers} ${since} ${until} ${role} placeholders (nested to any
    # depth). When set, it replaces the *_key flat body above. time_format
    # renders the time placeholders; records_path locates the response array.
    body_template: dict[str, Any] | None = None
    time_format: str = "epoch"
    records_path: str | None = None

    def validate(self) -> None:
        if self.type not in {"file", "http"}:
            raise ConfigError(f"unknown source type {self.type!r}; use 'file' or 'http'")
        if self.type == "file" and not self.path:
            raise ConfigError("source type 'file' needs a 'path'")
        if self.type == "http" and not self.url:
            raise ConfigError("source type 'http' needs a 'url'")
        if self.time_format not in {"epoch", "epoch_ms", "iso"}:
            raise ConfigError(
                f"unknown time_format {self.time_format!r}; "
                "use 'epoch', 'epoch_ms', or 'iso'"
            )
        if self.body_template is not None and not isinstance(self.body_template, dict):
            raise ConfigError("body_template must be a JSON object")


@dataclass(frozen=True)
class AppConfig:
    params: TreeParams
    fields: FieldMap = FieldMap()
    source: SourceConfig = field(default_factory=SourceConfig)
    output_format: str = "tree"
    output_path: str | None = None
    verbose: bool = False

    def validate(self) -> None:
        self.params.validate()
        self.source.validate()
