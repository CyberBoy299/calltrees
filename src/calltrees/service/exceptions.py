"""Service-level errors.

These are raised anywhere in the service and translated to HTTP responses in
exactly one place (`api/errors.py`), so routes never build error responses by
hand. The library's own `ConfigError` / `CallTreesError` pass through the same
translation table.
"""

from __future__ import annotations

__all__ = ["JobNotFoundError", "ResultNotReadyError"]


class JobNotFoundError(LookupError):
    """No job with this id exists (never did, or it was pruned). -> 404."""

    def __init__(self, job_id: str):
        super().__init__(f"no job {job_id!r}")
        self.job_id = job_id


class ResultNotReadyError(RuntimeError):
    """The job exists but has nothing renderable: still running, or failed. -> 409."""
