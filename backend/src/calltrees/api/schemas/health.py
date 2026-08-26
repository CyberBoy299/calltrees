"""Shape of the liveness probe."""

from __future__ import annotations

from pydantic import BaseModel

__all__ = ["HealthView"]


class HealthView(BaseModel):
    status: str
    version: str
    providers: int
    jobs: int
    # What this deployment can do beyond the baseline, so a client can hide a
    # control rather than offer one that would quietly do nothing.
    # {"summaries", "scores", "identities", "transcripts"} -- see llm/,
    # scoring/, identity/ and transcripts/ for the switches behind each.
    features: dict[str, bool] = {}
