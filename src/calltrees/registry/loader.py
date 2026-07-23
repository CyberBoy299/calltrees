"""RegistryLoader: services.json on disk -> a ServiceRegistry in memory.

Secrets are not stored in the file. `${ENV_VAR}` anywhere in a string value is
substituted from the environment at load time, so the registry can be committed
or mounted while tokens arrive as environment variables. A missing variable is
a startup error, not a silent empty header.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from calltrees import ConfigError, FieldMap, SourceConfig

from .presets import ServicePreset
from .registry import ServiceRegistry

__all__ = ["RegistryLoader", "load_registry"]

_ENV_TOKEN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class RegistryLoader:
    """Reads and validates the registry file.

    Kept separate from ServiceRegistry so lookup code never touches the
    filesystem or the environment -- which is also what makes the registry
    trivial to construct in tests.
    """

    ALLOWED_KEYS = frozenset({"source", "fields", "description"})

    def load(self, path: str | Path) -> ServiceRegistry:
        """Read the registry file. A missing file yields an empty registry.

        An empty registry is not an error: the API still accepts inline sources
        and uploaded records, which is exactly how you try the service before
        wiring it to anything real.
        """
        location = Path(path)
        if not location.exists():
            return ServiceRegistry({})

        try:
            raw = json.loads(location.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{location} is not valid JSON: {exc}") from None

        if not isinstance(raw, dict) or "services" not in raw:
            raise ConfigError(f"{location} must be an object with a 'services' key")

        services = raw["services"]
        if not isinstance(services, dict):
            raise ConfigError(f"{location}: 'services' must be an object")

        return ServiceRegistry(
            {name: self._preset(name, entry) for name, entry in services.items()}
        )

    def _preset(self, name: str, raw: dict[str, Any]) -> ServicePreset:
        if not isinstance(raw, dict):
            raise ConfigError(f"service {name!r} must be a JSON object")

        unknown = set(raw) - self.ALLOWED_KEYS
        if unknown:
            raise ConfigError(
                f"service {name!r} has unknown key(s): {', '.join(sorted(unknown))}"
            )

        source_raw = dict(self._expand(raw.get("source", {})))
        if "role_values" in source_raw:
            source_raw["role_values"] = tuple(source_raw["role_values"])

        try:
            source = SourceConfig(**source_raw)
        except TypeError as exc:
            raise ConfigError(f"service {name!r} has a bad 'source': {exc}") from None

        try:
            fields = FieldMap(**raw.get("fields", {}))
        except TypeError as exc:
            raise ConfigError(f"service {name!r} has a bad 'fields': {exc}") from None

        # Reuse the library's own validation rather than duplicating the rules.
        source.validate()

        return ServicePreset(
            name=name,
            source=source,
            fields=fields,
            description=str(raw.get("description", "")),
        )

    def _expand(self, value: Any) -> Any:
        """Recursively substitute ${ENV_VAR} in string values."""
        if isinstance(value, str):

            def replace(match: re.Match[str]) -> str:
                name = match.group(1)
                found = os.environ.get(name)
                if found is None:
                    raise ConfigError(
                        f"registry references ${{{name}}} but that variable is not set"
                    )
                return found

            return _ENV_TOKEN.sub(replace, value)
        if isinstance(value, dict):
            return {key: self._expand(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._expand(item) for item in value]
        return value


def load_registry(path: str | Path) -> ServiceRegistry:
    """Convenience wrapper for the common case."""
    return RegistryLoader().load(path)
