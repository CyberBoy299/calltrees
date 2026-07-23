"""Shape of the liveness probe."""

from __future__ import annotations

from pydantic import BaseModel

__all__ = ["HealthView"]


class HealthView(BaseModel):
    status: str
    version: str
    services: int
    jobs: int
