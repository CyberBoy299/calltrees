"""ServicePreset: one configured CDR service."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from calltrees import FieldMap, SourceConfig

__all__ = ["ServicePreset"]


@dataclass(frozen=True)
class ServicePreset:
    """One configured CDR service: how to reach it, and how to read its rows."""

    name: str
    source: SourceConfig
    fields: FieldMap
    description: str = ""

    def public(self) -> dict[str, Any]:
        """Safe to hand to the browser: transport shape and field mapping, no secrets."""
        return {
            "name": self.name,
            "description": self.description,
            "type": self.source.type,
            # The URL is useful for operators to confirm targeting; headers
            # (which carry tokens) are deliberately never included.
            "target": self.source.url or self.source.path,
            "chunk_size": self.source.chunk_size,
            "fields": {
                "call_id": self.fields.call_id,
                "caller": self.fields.caller,
                "receiver": self.fields.receiver,
                "start": self.fields.start,
                "end": self.fields.end,
            },
        }
