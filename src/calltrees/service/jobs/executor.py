"""JobExecutor: runs build work on a bounded pool.

Owns exactly one concern: taking a Job through queued -> running -> done/error
around a callable. What the work *is* (resolving sources, building trees) is
the builds package's business -- the executor would run any BuildWork.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from calltrees import BuildResult, CallTreesError, measure

from .models import Job

__all__ = ["BuildWork", "JobExecutor"]

# The work a job performs: given a progress callback, produce a result.
BuildWork = Callable[[Callable[[str], None]], BuildResult]


class JobExecutor:
    def __init__(self, max_workers: int = 4):
        self._pool = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="calltrees-build"
        )

    def submit(self, job: Job, work: BuildWork) -> None:
        self._pool.submit(self._run, job, work)

    def _run(self, job: Job, work: BuildWork) -> None:
        job.start()
        try:
            result = work(job.log)
        except CallTreesError as exc:
            # Expected, domain-level failures: bad config, unreachable source,
            # still rate limited after retries. Report the message, not a stack.
            job.fail(str(exc))
            job.log(f"failed: {exc}")
        except Exception as exc:  # noqa: BLE001 - a job must never kill the worker
            job.fail(f"{type(exc).__name__}: {exc}")
            job.log(f"failed: {job.error}")
            traceback.print_exc()
        else:
            job.succeed(result, measure(result))
            job.log(f"done: {result.size()} call(s) in {result.tree_count()} tree(s)")

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
