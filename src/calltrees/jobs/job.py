"""The Job entity: one build, from queued to done or error.

All mutation goes through methods that take the job's lock, so the executor
thread writing and the API thread reading `snapshot()` never see a torn state.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from calltrees import BuildResult, ForestMetrics

__all__ = ["Job", "JobStatus"]


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"

    @property
    def finished(self) -> bool:
        return self in (JobStatus.DONE, JobStatus.ERROR)


@dataclass
class Job:
    id: str
    status: JobStatus = JobStatus.QUEUED
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    progress: list[str] = field(default_factory=list)
    error: str | None = None
    result: BuildResult | None = None
    metrics: ForestMetrics | None = None
    # Fetch counters from RemoteCallSource, when the source kept any.
    source_stats: dict[str, Any] | None = None

    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def new(cls) -> Job:
        return cls(id=uuid.uuid4().hex[:16])

    # -- state transitions (called by the executor) --------------------------

    def start(self) -> None:
        with self._lock:
            self.status = JobStatus.RUNNING
            self.started_at = time.time()

    def succeed(self, result: BuildResult, metrics: ForestMetrics) -> None:
        with self._lock:
            self.result = result
            self.metrics = metrics
            self.status = JobStatus.DONE
            self.finished_at = time.time()

    def fail(self, message: str) -> None:
        with self._lock:
            self.status = JobStatus.ERROR
            self.error = message
            self.finished_at = time.time()

    def log(self, message: str) -> None:
        with self._lock:
            self.progress.append(message)

    def record_source_stats(self, stats: dict[str, Any]) -> None:
        with self._lock:
            self.source_stats = stats

    # -- reading -------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """A consistent view for the API, taken under the lock."""
        with self._lock:
            summary = None
            if self.result is not None:
                summary = {
                    "calls": self.result.size(),
                    "trees": self.result.tree_count(),
                    "roots": self.result.root_count(),
                    "depth": self.result.depth(),
                    "layers_expanded": self.result.layers_expanded,
                    "truncated_nodes": self.result.truncated_nodes,
                    "trees_filtered": self.result.trees_filtered,
                    "cross_links": self.result.cross_links,
                    "roots_merged": self.result.roots_merged,
                }
            return {
                "id": self.id,
                "status": self.status.value,
                "created_at": self.created_at,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "progress": list(self.progress),
                "error": self.error,
                "metrics": self.metrics.as_dict() if self.metrics else None,
                "summary": summary,
                "source_stats": self.source_stats,
            }

    @property
    def finished(self) -> bool:
        return self.status.finished
