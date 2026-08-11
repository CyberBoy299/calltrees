"""BuildService: the facade the API routes talk to.

One class owns the lifecycle of a build -- resolve, enqueue, look up, render,
forget -- composing the resolver, the job store, the executor and the renderer.
Routes call these methods and nothing else, so the HTTP layer stays free of
build logic and this class stays free of HTTP.
"""

from __future__ import annotations

import logging

from calltrees import build_trees
from calltrees.engine.scores import apply_scores, plan_scoring
from calltrees.engine.summary import plan_hops
from calltrees.render import DEFAULT_LANGUAGE

from ..api.schemas import BuildRequest
from ..exceptions import JobNotFoundError, ResultNotReadyError
from ..jobs import Job, JobExecutor, JobStatus, JobStore
from ..llm import HopSummarizer
from ..scoring import CallScorer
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
        scorer: CallScorer | None = None,
    ):
        self._resolver = resolver
        self._store = store
        self._executor = executor
        self._renderer = renderer
        # Optional on purpose: no summariser is a working service, not a
        # broken one, and every existing caller constructs one without it.
        self._summarizer = summarizer
        # Likewise. A deployment with no scoring service still builds trees;
        # it just does not colour or rank them.
        self._scorer = scorer

    def scores_available(self) -> bool:
        """Whether this deployment can score trees at all.

        Advertised through /api/health so the UI hides the control rather than
        offering a switch that would quietly do nothing.
        """
        return self._scorer is not None and self._scorer.available()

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

        # Scores before summaries: both are commentary on a finished forest and
        # neither can fail it, but scoring is the one that changes how the
        # forest is presented (ordering, colour), so it goes first.
        if request.score:
            self._score(result, progress)
        if request.summarize:
            self._summarize(result, progress)
        return result

    def _score(self, result, progress: Progress) -> None:
        """Attach a score to every tree, if this deployment can fetch them.

        Runs after the forest is complete and never raises, for the same reason
        `_summarize` does not: the trees are the product and a score is a
        judgement passed on them, so a scoring service that is missing,
        unconfigured or unreachable costs the caller the colours, not a build.

        The whole forest's call ids go out in one planned batch sequence rather
        than tree by tree. The service scores calls and knows nothing of trees,
        so batching across them is both cheaper and the only shape that lets a
        call appearing under two seeds be asked about once -- `apply_scores`
        then fans the one answer back to every tree it belongs to.
        """
        if self._scorer is None or not self._scorer.available():
            progress("scores: not configured on this server, skipping")
            return

        call_ids = plan_scoring(result)
        if not call_ids:
            return

        progress(f"scoring {len(call_ids)} call(s)...")
        fetched = self._scorer.score(call_ids)
        config = self._scorer.config
        report = apply_scores(
            result,
            fetched.scores,
            aggregate=config.aggregate,
            scale_min=config.scale_min,
            scale_max=config.scale_max,
            truncated=fetched.truncated,
            error=fetched.error,
        )
        result.scores = report

        if fetched.error:
            progress(f"scores: {fetched.error}")
        if fetched.truncated:
            progress(f"scores: {fetched.truncated} call(s) past the cap were skipped")
        if report.unknown_ids:
            progress(
                f"scores: ignored {report.unknown_ids} score(s) for call(s) that are "
                f"not in this forest"
            )
        progress(
            f"scored {report.scored_trees} of {len(report.trees)} tree(s) "
            f"from {len(report.calls)} call score(s)"
        )
        logger.info(
            "scored %d of %d tree(s)", report.scored_trees, len(report.trees),
            extra={"event": "build.scored", "trees": len(report.trees),
                   "scored_trees": report.scored_trees,
                   "calls": len(call_ids), "scored_calls": len(report.calls)},
        )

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
