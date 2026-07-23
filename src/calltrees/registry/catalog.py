"""ProviderCatalog: lookup over the loaded presets."""

from __future__ import annotations

from calltrees import ConfigError

from .provider import CdrProvider

__all__ = ["ProviderCatalog"]


class ProviderCatalog:
    """Named presets, loaded once at startup."""

    def __init__(self, presets: dict[str, CdrProvider]):
        self._presets = presets

    def __len__(self) -> int:
        return len(self._presets)

    def names(self) -> list[str]:
        return sorted(self._presets)

    def all(self) -> list[CdrProvider]:
        return [self._presets[name] for name in self.names()]

    def get(self, name: str) -> CdrProvider:
        try:
            return self._presets[name]
        except KeyError:
            known = ", ".join(self.names()) or "none configured"
            raise ConfigError(f"unknown service {name!r}; known: {known}") from None
