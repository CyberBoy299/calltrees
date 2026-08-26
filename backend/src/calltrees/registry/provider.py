"""CdrProvider: one configured CDR provider.

A provider is EITHER single-source (`source`) or prefix-routed (`routes`): a
routed provider partitions one database across several endpoints, each serving
a fixed set of phone prefixes, but shares one field mapping. The loader enforces
that exactly one of the two is set.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from calltrees import FieldMap, SourceConfig

__all__ = ["CdrProvider", "PrefixRouteConfig"]


def _shown(names: tuple[str, ...]) -> str | list[str]:
    """A field for display: the key, or the list of keys when it has fallbacks.

    One key stays a plain string so nothing downstream has to special-case the
    ordinary provider just because fallbacks exist for the awkward ones.
    """
    return names[0] if len(names) == 1 else list(names)


@dataclass(frozen=True)
class PrefixRouteConfig:
    """One endpoint of a routed provider, and the prefixes it serves.

    A route with `is_default` catches numbers that match no other prefix; its
    `prefixes` are ignored.
    """

    prefixes: tuple[str, ...]
    source: SourceConfig
    is_default: bool = False


@dataclass(frozen=True)
class CdrProvider:
    """One configured CDR provider: how to reach it, and how to read its rows."""

    name: str
    fields: FieldMap
    description: str = ""
    source: SourceConfig | None = None
    routes: tuple[PrefixRouteConfig, ...] = field(default_factory=tuple)

    @property
    def is_routed(self) -> bool:
        return bool(self.routes)

    def public(self) -> dict[str, Any]:
        """Safe to hand to the browser: transport shape and field mapping, no secrets."""
        base = {
            "name": self.name,
            "description": self.description,
            "fields": {
                name: _shown(getattr(self.fields, name))
                for name in ("call_id", "caller", "receiver",
                             "caller_name", "receiver_name", "start", "end")
            },
        }
        if self.is_routed:
            # Prefix -> host, so an operator can confirm the partitioning.
            # Headers (which carry tokens) are never included.
            targets = "; ".join(
                f"{'/'.join(route.prefixes) or 'default'} → "
                f"{route.source.url or route.source.path}"
                for route in self.routes
            )
            return {**base, "type": "routed", "target": targets,
                    "chunk_size": self.routes[0].source.chunk_size}

        assert self.source is not None
        return {**base, "type": self.source.type,
                "target": self.source.url or self.source.path,
                "chunk_size": self.source.chunk_size}
