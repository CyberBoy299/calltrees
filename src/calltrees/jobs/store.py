"""JobStore: remembers jobs, nothing more.

Execution lives in JobExecutor; this class only answers "which jobs exist"
and keeps memory bounded (finished jobs expire after a TTL, and an absolute
cap evicts oldest-finished first).
"""

from __future__ import annotations

import threading
import time

from .models import Job

__all__ = ["JobStore"]


class JobStore:
    def __init__(self, max_jobs: int = 200, ttl_seconds: float = 3600.0):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.max_jobs = max_jobs
        self.ttl_seconds = ttl_seconds

    def __len__(self) -> int:
        with self._lock:
            return len(self._jobs)

    def create(self) -> Job:
        job = Job.new()
        with self._lock:
            self._jobs[job.id] = job
        self._prune()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def forget(self, job_id: str) -> None:
        """Drop a job's result early. A running job is left to finish."""
        with self._lock:
            self._jobs.pop(job_id, None)

    def _prune(self) -> None:
        """Drop finished jobs that are old, then oldest-first if still over cap."""
        now = time.time()
        with self._lock:
            expired = [
                job_id
                for job_id, job in self._jobs.items()
                if job.finished
                and job.finished_at is not None
                and now - job.finished_at > self.ttl_seconds
            ]
            for job_id in expired:
                del self._jobs[job_id]

            if len(self._jobs) > self.max_jobs:
                finished = sorted(
                    (job for job in self._jobs.values() if job.finished),
                    key=lambda job: job.finished_at or job.created_at,
                )
                for job in finished[: len(self._jobs) - self.max_jobs]:
                    self._jobs.pop(job.id, None)
