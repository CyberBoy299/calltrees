"""CatalogLoader: providers.json on disk -> a ProviderCatalog in memory.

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

from .catalog import ProviderCatalog
from .provider import CdrProvider, PrefixRouteConfig

__all__ = ["CatalogLoader", "load_catalog"]

_ENV_TOKEN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class CatalogLoader:
    """Reads and validates the registry file.

    Kept separate from ProviderCatalog so lookup code never touches the
    filesystem or the environment -- which is also what makes the registry
    trivial to construct in tests.
    """

    ALLOWED_KEYS = frozenset({"source", "routes", "fields", "description"})

    def load(self, path: str | Path) -> ProviderCatalog:
        """Read the registry file. A missing file yields an empty registry.

        An empty registry is not an error: the API still accepts inline sources
        and uploaded records, which is exactly how you try the provider before
        wiring it to anything real.
        """
        location = Path(path)
        if not location.exists():
            return ProviderCatalog({})

        try:
            raw = json.loads(location.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{location} is not valid JSON: {exc}") from None

        if not isinstance(raw, dict) or "providers" not in raw:
            raise ConfigError(f"{location} must be an object with a 'providers' key")

        providers = raw["providers"]
        if not isinstance(providers, dict):
            raise ConfigError(f"{location}: 'providers' must be an object")

        return ProviderCatalog(
            {name: self._provider(name, entry) for name, entry in providers.items()}
        )

    def _provider(self, name: str, raw: dict[str, Any]) -> CdrProvider:
        if not isinstance(raw, dict):
            raise ConfigError(f"provider {name!r} must be a JSON object")

        unknown = set(raw) - self.ALLOWED_KEYS
        if unknown:
            raise ConfigError(
                f"provider {name!r} has unknown key(s): {', '.join(sorted(unknown))}"
            )

        has_source, has_routes = "source" in raw, "routes" in raw
        if has_source == has_routes:
            raise ConfigError(
                f"provider {name!r} needs exactly one of 'source' or 'routes'"
            )

        try:
            # A field may name one key or a list of candidates tried in order,
            # so the value is passed through as given and FieldMap normalises it.
            fields = FieldMap(**self._expand(raw.get("fields", {})))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"provider {name!r} has a bad 'fields': {exc}") from None
        description = str(raw.get("description", ""))

        if has_routes:
            routes = self._routes(name, raw["routes"])
            return CdrProvider(
                name=name, fields=fields, description=description, routes=routes
            )

        source = self._source(name, raw["source"])
        return CdrProvider(
            name=name, fields=fields, description=description, source=source
        )

    def _source(self, name: str, raw: Any) -> SourceConfig:
        source_raw = dict(self._expand(raw))
        if "role_values" in source_raw:
            source_raw["role_values"] = tuple(source_raw["role_values"])
        try:
            source = SourceConfig(**source_raw)
        except TypeError as exc:
            raise ConfigError(f"provider {name!r} has a bad 'source': {exc}") from None
        source.validate()  # reuse the library's own rules
        return source

    def _routes(self, name: str, raw: Any) -> tuple[PrefixRouteConfig, ...]:
        if not isinstance(raw, list) or not raw:
            raise ConfigError(f"provider {name!r}: 'routes' must be a non-empty list")

        routes: list[PrefixRouteConfig] = []
        seen_prefixes: set[str] = set()
        defaults = 0
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict) or "source" not in entry:
                raise ConfigError(
                    f"provider {name!r} route {index} must be an object with a 'source'"
                )
            is_default = bool(entry.get("default", False))
            prefixes = tuple(entry.get("prefixes", ()))
            if is_default:
                defaults += 1
            elif not prefixes:
                raise ConfigError(
                    f"provider {name!r} route {index} needs 'prefixes' "
                    "(or mark it \"default\": true)"
                )
            for prefix in prefixes:
                if prefix in seen_prefixes:
                    raise ConfigError(
                        f"provider {name!r}: prefix {prefix!r} is claimed by two routes"
                    )
                seen_prefixes.add(prefix)
            source = self._source(f"{name} route {index}", entry["source"])
            routes.append(PrefixRouteConfig(prefixes, source, is_default))

        if defaults > 1:
            raise ConfigError(f"provider {name!r} has more than one default route")
        return tuple(routes)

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


def load_catalog(path: str | Path) -> ProviderCatalog:
    """Convenience wrapper for the common case."""
    return CatalogLoader().load(path)
