"""Configuration loading.

A JSON config file keeps long invocations out of shell history and lets the
service be pointed at a different environment without touching code. CLI flags
override the file, which overrides the defaults.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .errors import ConfigError
from .models import DEFAULT_MAX_CALL_DURATION, FieldMap, TreeParams

__all__ = ["SourceConfig", "AppConfig", "load_config"]


@dataclass(frozen=True)
class SourceConfig:
    """Where records come from.

    type "file" reads a local export; type "http" posts batches to a service.
    Credentials belong in the environment or in headers supplied here -- never
    committed. See docs/configuration.md.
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


_PARAM_KEYS = {
    "start_time", "end_time", "time_difference_between_calls",
    "phone_numbers_expansion", "is_tree_up", "max_layers",
    "minimal_call_length", "fan_out_limit", "max_call_duration",
}


def load_config(path: str | Path) -> AppConfig:
    """Read a JSON config file into an AppConfig."""
    location = Path(path)
    try:
        raw = json.loads(location.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"no config file at {location}") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{location} is not valid JSON: {exc}") from None

    if not isinstance(raw, dict):
        raise ConfigError(f"{location} must contain a JSON object")

    unknown = set(raw) - _PARAM_KEYS - {"fields", "source", "output_format",
                                        "output_path", "verbose"}
    if unknown:
        raise ConfigError(f"unknown config key(s): {', '.join(sorted(unknown))}")

    missing = {"start_time", "end_time", "time_difference_between_calls",
               "phone_numbers_expansion"} - set(raw)
    if missing:
        raise ConfigError(f"config is missing: {', '.join(sorted(missing))}")

    params = TreeParams(
        start_time=raw["start_time"],
        end_time=raw["end_time"],
        time_difference_between_calls=float(raw["time_difference_between_calls"]),
        phone_numbers_expansion=list(raw["phone_numbers_expansion"]),
        is_tree_up=bool(raw.get("is_tree_up", True)),
        max_layers=int(raw.get("max_layers", 3)),
        minimal_call_length=float(raw.get("minimal_call_length", 0.0)),
        fan_out_limit=raw.get("fan_out_limit"),
        max_call_duration=float(raw.get("max_call_duration", DEFAULT_MAX_CALL_DURATION)),
    )

    source_raw = dict(raw.get("source", {}))
    if "role_values" in source_raw:
        source_raw["role_values"] = tuple(source_raw["role_values"])

    config = AppConfig(
        params=params,
        fields=FieldMap(**raw.get("fields", {})),
        source=SourceConfig(**source_raw),
        output_format=raw.get("output_format", "tree"),
        output_path=raw.get("output_path"),
        verbose=bool(raw.get("verbose", False)),
    )
    config.validate()
    return config


def override(config: AppConfig, **changes: Any) -> AppConfig:
    """Apply non-None overrides, splitting them across the nested dataclasses."""
    param_changes = {k: v for k, v in changes.items()
                     if k in _PARAM_KEYS and v is not None}
    app_changes = {k: v for k, v in changes.items()
                   if k not in _PARAM_KEYS and v is not None}

    if param_changes:
        app_changes["params"] = replace(config.params, **param_changes)
    return replace(config, **app_changes) if app_changes else config
