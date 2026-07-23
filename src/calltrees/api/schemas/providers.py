"""Shape of one registry entry as shown to the browser (no secrets)."""

from __future__ import annotations

from pydantic import BaseModel

__all__ = ["ProviderView"]


class ProviderView(BaseModel):
    name: str
    description: str = ""
    type: str
    target: str | None = None
    chunk_size: int
    fields: dict[str, str]
