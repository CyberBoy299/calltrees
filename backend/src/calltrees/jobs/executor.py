"""JobExecutor: runs build work on a bounded pool.

Owns exactly one concern: taking a Job through queued -> running -> done/error
around a callable. What the work *is* (resolving sources, building trees) is
the builds package's business -- the executor would run any BuildWork.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from calltrees import BuildResult, CallTreesError, measure

from ..log import job_context
from .job import Job

__all__ = ["BuildWork", "JobExecutor"]

logger = logging.getLogger("calltrees.jobs")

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
        # job_context stamps job.id onto every record emitted while this build
        # runs -- including provider calls in the engine's own worker threads,
        # which copy this context.
        with job_context(job.id):
            self._run_in_context(job, work)

    def _run_in_context(self, job: Job, work: BuildWork) -> None:
        job.start()
        started = time.monotonic()
        logger.info("job started", extra={"event": "job.started"})
        try:
            result = work(job.log)
        except CallTreesError as exc:
            # Expected, domain-level failures: bad config, unreachable source,
            # still rate limited after retries. The job carries the message;
            # the traceback goes to the log (at debug) for whoever is diagnosing.
            job.fail(str(exc))
            job.log(f"failed: {exc}")
            logger.warning(
                "job failed: %s", exc,
                extra={"event": "job.failed", "error": str(exc),
                       "error_type": type(exc).__name__,
                       "duration_ms": _ms(started)},
            )
            logger.debug("failure traceback", exc_info=True)
        except Exception as exc:  # noqa: BLE001 - a job must never kill the worker
            job.fail(f"{type(exc).__name__}: {exc}")
            job.log(f"failed: {job.error}")
            logger.exception(
                "job crashed",
                extra={"event": "job.crashed", "error": str(exc),
                       "error_type": type(exc).__name__,
                       "duration_ms": _ms(started)},
            )
        else:
            job.succeed(result, measure(result))
            job.log(f"done: {result.size()} call(s) in {result.tree_count()} tree(s)")
            logger.info(
                "job done: %d call(s) in %d tree(s)",
                result.size(), result.tree_count(),
                extra={"event": "job.done", "calls": result.size(),
                       "trees": result.tree_count(), "duration_ms": _ms(started)},
            )

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
