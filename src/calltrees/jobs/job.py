"""The Job entity: one build, from queued to done or error.

All mutation goes through methods that take the job's lock, so the executor
thread writing and the API thread reading `snapshot()` never see a torn state.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from calltrees import BuildResult, ForestMetrics

__all__ = ["Job", "JobStatus", "Phase", "PhaseState"]


class PhaseState(StrEnum):
    """Where one part of a build has got to.

    A build is not one thing happening. The forest is built, and then up to
    four commentaries are fetched onto it -- scores, cards, transcripts,
    summaries -- each a round trip to a different service, each taking as long
    as that service takes. Until this existed the job said "running" for the
    whole of it, so a reader watching a finished-looking forest had no way to
    tell whether the scores were still coming or had already decided not to.

    SKIPPED and FAILED are deliberately not the same state. Skipped means
    nobody asked, or there was nothing to ask about, or the deployment has no
    such service -- the forest is complete as it stands. Failed means the
    question WAS asked and went unanswered, so what is missing might have been
    there. Reading the second as the first is how an outage becomes a finding.
    """

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"

    @property
    def finished(self) -> bool:
        return self is not PhaseState.PENDING and self is not PhaseState.RUNNING


@dataclass(frozen=True)
class Phase:
    """One part of a build, and what it has to say for itself.

    `note` is the short human sentence -- "36 of 40 call(s)", "not configured
    on this server" -- so a pill in the UI can say what happened without the
    reader opening the progress log.
    """

    state: PhaseState = PhaseState.PENDING
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"state": self.state.value, "note": self.note}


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
    # The forest as it stood after the last expansion step, already rendered to
    # a payload. A dict rather than a BuildResult on purpose: the builder keeps
    # growing the object it handed us, so anything held onto has to be a copy
    # taken there and then, and `as_dict()` is the copy every renderer wants.
    partial: dict[str, Any] | None = None
    # Bumped with each one, so a client can tell "new layer" from "same layer,
    # polled again" without comparing payloads.
    partial_seq: int = 0
    # What each part of this build is doing, in the order they run. Insertion
    # order IS the display order, which is why it is planned in one call.
    phases: dict[str, Phase] = field(default_factory=dict)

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

    def plan_phases(self, names: Sequence[str]) -> None:
        """Declare the parts this build will have, all of them pending.

        Declared up front rather than as each one starts, so a reader sees
        "scores: pending" while the forest is still being built and knows
        something more is coming -- rather than watching parts appear one at a
        time with no way to tell whether the last one has been and gone.
        """
        with self._lock:
            self.phases = {name: Phase() for name in names}

    def set_phase(self, name: str, state: PhaseState, note: str = "") -> None:
        with self._lock:
            self.phases[name] = Phase(state, note)

    def log(self, message: str) -> None:
        with self._lock:
            self.progress.append(message)

    def record_source_stats(self, stats: dict[str, Any]) -> None:
        with self._lock:
            self.source_stats = stats

    def record_partial(self, payload: dict[str, Any]) -> None:
        """Publish the forest as it stands, so a long build can be watched.

        Kept even after the job finishes rather than cleared: a client that
        polls once more after `done` should get the finished result, and the
        one place that decides which to serve is `BuildService.render`.
        """
        with self._lock:
            self.partial = payload
            self.partial_seq += 1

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
                "partial_seq": self.partial_seq,
                "phases": {
                    name: phase.as_dict() for name, phase in self.phases.items()
                },
            }

    def partial_payload(self) -> dict[str, Any] | None:
        """The last published forest, under the lock that wrote it."""
        with self._lock:
            return self.partial

    @property
    def finished(self) -> bool:
        return self.status.finished
