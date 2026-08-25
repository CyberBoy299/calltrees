"""Background build jobs.

A build is blocking, standard-library code that runs its own thread pool for
fetching, so each job gets a worker thread rather than an asyncio rewrite of
the core. The library already reports through a `progress: (str) -> None`
callback; that callback is pointed at a per-job buffer, which is what both the
status endpoint and the SSE stream read.

Split by responsibility:

    models.py     Job + JobStatus -- the entity, owning its state transitions
    store.py      JobStore -- remembers jobs, bounds memory (TTL + cap)
    executor.py   JobExecutor -- runs work on a pool, walks a job through it

The store is in-memory and therefore single-process. That is deliberate for a
first internal deployment; running multiple workers would need a shared store
(Redis or similar) -- see docs/service.md.
"""

from .executor import BuildWork, JobExecutor
from .job import Job, JobStatus, Phase, PhaseState
from .store import JobStore

__all__ = [
    "BuildWork", "Job", "JobExecutor", "JobStatus", "JobStore",
    "Phase", "PhaseState",
]
