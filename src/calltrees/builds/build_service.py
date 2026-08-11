"""BuildService: the facade the API routes talk to.

One class owns the lifecycle of a build -- resolve, enqueue, look up, render,
forget -- composing the resolver, the job store, the executor and the renderer.
Routes call these methods and nothing else, so the HTTP layer stays free of
build logic and this class stays free of HTTP.
"""

from __future__ import annotations

import logging

from calltrees import build_trees
from calltrees.engine.summary import plan_hops
from calltrees.render import DEFAULT_LANGUAGE

from ..api.schemas import BuildRequest
from ..exceptions import JobNotFoundError, ResultNotReadyError
from ..jobs import Job, JobExecutor, JobStatus, JobStore
from ..llm import HopSummarizer
from .renderer import RenderedResult, ResultRenderer
from .resolver import BuildResolver
from .strategies import Progress, SourceStrategy

__all__ = ["BuildService"]

logger = logging.getLogger("calltrees.builds")


class BuildService:
    def __init__(
        self,
        resolver: BuildResolver,
        store: JobStore,
        executor: JobExecutor,
        renderer: ResultRenderer,
        summarizer: HopSummarizer | None = None,
    ):
        self._resolver = resolver
        self._store = store
        self._executor = executor
        self._renderer = renderer
        # Optional on purpose: no summariser is a working service, not a
        # broken one, and every existing caller constructs one without it.
        self._summarizer = summarizer

    def summaries_available(self) -> bool:
        """Whether this deployment can write hop summaries at all.

        The API advertises this so the UI can hide the control rather than
        offering a switch that would quietly do nothing.
        """
        return self._summarizer is not None and self._summarizer.available()

    def __len__(self) -> int:
        return len(self._store)

    def submit(self, request: BuildRequest) -> Job:
        """Resolve now (bad input fails here, synchronously), run later."""
        strategy = self._resolver.strategy_for(request)
        config = strategy.resolve(request)

        job = self._store.create()
        # Logged inside the request context, so this line joins the request_id
        # to the job_id -- the one hop from an HTTP call to its background job.
        logger.info(
            "build queued: job %s (%s)", job.id, request.direction_label(),
            extra={"event": "build.queued", "job_id": job.id,
                   "source": request.source_label()},
        )

        def work(progress: Progress):
            return self._execute(request, strategy, config, job, progress)

        self._executor.submit(job, work)
        return job

    def _execute(
        self,
        request: BuildRequest,
        strategy: SourceStrategy,
        config,
        job: Job,
        progress: Progress,
    ):
        """The body of one build, on the worker thread."""
        source = strategy.create_source(request, config, progress)
        result = build_trees(source, config.params, progress=progress)

        # Fetch counters, when the source kept any (RemoteCallSource.stats).
        stats = getattr(source, "stats", None)
        if stats is not None:
            job.record_source_stats(stats.as_dict())

        if request.summarize:
            self._summarize(result, progress)
        return result

    def _summarize(self, result, progress: Progress) -> None:
        """Attach one sentence per hop, if this deployment can write them.

        Runs after the forest is complete and never raises: the trees are the
        product and a summary is a commentary on them, so a summariser that is
        missing, unconfigured or unreachable costs the caller a paragraph, not
        a build. Whatever went wrong is reported in the progress log, which is
        where the user is already looking.
        """
        if self._summarizer is None or not self._summarizer.available():
            progress("summaries: not configured on this server, skipping")
            return

        hops = plan_hops(result)
        if not hops:
            return

        progress(f"summarising {len(hops)} hop(s)...")
        summary = self._summarizer.summarize(hops)
        result.summaries = summary.sentences

        if summary.error:
            progress(f"summaries: {summary.error}")
        if summary.truncated:
            progress(f"summaries: {summary.truncated} hop(s) past the cap were skipped")
        logger.info(
            "summarised %d of %d hop(s)", len(summary.sentences), len(hops),
            extra={"event": "build.summarised", "hops": len(hops),
                   "written": len(summary.sentences)},
        )

    def job(self, job_id: str) -> Job:
        found = self._store.get(job_id)
        if found is None:
            raise JobNotFoundError(job_id)
        return found

    def render(
        self, job_id: str, format_name: str, lang: str = DEFAULT_LANGUAGE
    ) -> RenderedResult:
        job = self.job(job_id)
        if job.status is JobStatus.ERROR:
            raise ResultNotReadyError(job.error or "build failed")
        if job.status is not JobStatus.DONE or job.result is None:
            raise ResultNotReadyError(f"job is {job.status.value}, not finished")
        return self._renderer.render(job.result, format_name, lang)

    def forget(self, job_id: str) -> None:
        self.job(job_id)  # 404 for a job that never existed
        self._store.forget(job_id)
