"""BuildService: the facade the API routes talk to.

One class owns the lifecycle of a build -- resolve, enqueue, look up, render,
forget -- composing the resolver, the job store, the executor and the renderer.
Routes call these methods and nothing else, so the HTTP layer stays free of
build logic and this class stays free of HTTP.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from calltrees import BuildResult, build_trees, measure
from calltrees.engine.identity import apply_identities, plan_identities
from calltrees.engine.scores import apply_scores, plan_scoring
from calltrees.engine.summary import plan_hops
from calltrees.engine.transcripts import (
    TranscriptBook,
    apply_transcripts,
    plan_transcripts,
)
from calltrees.render import DEFAULT_LANGUAGE

from ..api.schemas import BuildRequest
from ..exceptions import JobNotFoundError, ResultNotReadyError
from ..identity import IdentityFetcher
from ..jobs import Job, JobExecutor, JobStatus, JobStore, PhaseState
from ..llm import HopSummarizer
from ..scoring import CallScorer
from ..transcripts import TranscriptFetcher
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
        identifier: IdentityFetcher | None = None,
        transcriber: TranscriptFetcher | None = None,
    ):
        self._resolver = resolver
        self._store = store
        self._executor = executor
        self._renderer = renderer
        # Every one of these four is optional on purpose: a deployment with
        # none of them still builds trees, which is the product. They are
        # commentary on a forest -- what a tree is worth, what was said on it,
        # who a number belongs to -- and each is switched off by simply not
        # being constructed.
        self._summarizer = summarizer
        self._scorer = scorer
        self._identifier = identifier
        self._transcriber = transcriber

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

    def identities_available(self) -> bool:
        """Whether this deployment can put a card to a number."""
        return self._identifier is not None and self._identifier.available()

    def transcripts_available(self) -> bool:
        """Whether this deployment can fetch what was said on a call."""
        return self._transcriber is not None and self._transcriber.available()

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

        # What this build is going to consist of, declared before any of it
        # runs. A build is one status ("running") covering up to five separate
        # waits, and without this a reader watching a complete-looking forest
        # cannot tell whether the scores are still coming or have already been
        # and found nothing. Only the parts this request actually asked for are
        # listed: a pill for a service nobody asked about is noise.
        job.plan_phases(
            ["trees"]
            + (["scores"] if request.score else [])
            + (["identities"] if request.identify else [])
            + (["transcripts"] if request.transcribe else [])
            + (["summaries"] if request.summarize else [])
        )

        def publish(result: BuildResult) -> None:
            """Hand the job a copy of the forest as it stands.

            Taken here rather than in the builder because this is where the
            copy is needed and where the cost belongs: one `as_dict()` and one
            `measure()` per expansion step, against a build that has just spent
            a network round trip on that step.
            """
            payload = result.as_dict()
            payload["metrics"] = measure(result).as_dict()
            job.record_partial(payload)

        job.set_phase("trees", PhaseState.RUNNING)
        result = build_trees(
            source, config.params, progress=progress, on_layer=publish
        )
        job.set_phase(
            "trees",
            PhaseState.DONE,
            f"{result.size()} call(s) in {result.tree_count()} tree(s)",
        )

        # Fetch counters, when the source kept any (RemoteCallSource.stats).
        stats = getattr(source, "stats", None)
        if stats is not None:
            job.record_source_stats(stats.as_dict())

        # Order matters only in that scoring goes first: all four are
        # commentary on a finished forest and none of them can fail it, but
        # scoring is the one that changes how the forest is PRESENTED
        # (ordering, colour), so a watcher sees the ranking settle before the
        # slower prose arrives on top of it. Each publishes when it lands, so
        # a live viewer gains colours, then cards, then words, rather than
        # waiting for the last of them.
        if request.score:
            with self._phase(job, "scores"):
                job.set_phase(
                    "scores",
                    *self._score(result, progress, request.package_id or ""),
                )
            publish(result)
        if request.identify:
            with self._phase(job, "identities"):
                job.set_phase("identities", *self._identify(result, progress))
            publish(result)
        if request.transcribe:
            with self._phase(job, "transcripts"):
                job.set_phase("transcripts", *self._transcribe(result, progress))
            publish(result)
        if request.summarize:
            with self._phase(job, "summaries"):
                job.set_phase("summaries", *self._summarize(result, progress))
        return result

    @contextmanager
    def _phase(self, job: Job, name: str) -> Iterator[None]:
        """Mark one commentary running, and never leave it that way.

        The four fetchers below catch their own failures and report them, so
        the ordinary path sets the finished state itself. This is for the
        extraordinary one: an exception on the way through would otherwise
        leave a pill spinning for the lifetime of the job, which says "still
        working" about something that stopped. A part that blew up says so and
        the build carries on -- these are commentaries, and none of them may
        fail a forest.
        """
        job.set_phase(name, PhaseState.RUNNING)
        try:
            yield
        except Exception as exc:  # noqa: BLE001 - a commentary never fails a build
            job.set_phase(name, PhaseState.FAILED, f"{type(exc).__name__}: {exc}")
            logger.exception(
                "%s failed", name,
                extra={"event": f"build.{name}_failed", "error": str(exc)},
            )

    def _score(
        self, result, progress: Progress, package_id: str = ""
    ) -> tuple[PhaseState, str]:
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
            return PhaseState.SKIPPED, "not configured on this server"

        call_ids = plan_scoring(result)
        if not call_ids:
            return PhaseState.SKIPPED, "no calls to score"

        progress(
            f"scoring {len(call_ids)} call(s)"
            + (f" for package {package_id}" if package_id else "")
            + "..."
        )
        fetched = self._scorer.score(call_ids, package_id=package_id)
        config = self._scorer.config
        report = apply_scores(
            result,
            fetched.scores,
            aggregate=config.aggregate,
            scale_min=config.scale_min,
            scale_max=config.scale_max,
            truncated=fetched.truncated,
            error=fetched.error,
            failed=set(fetched.failed),
            reasons=fetched.reasons,
            logics=fetched.logics,
            colors=config.colors,
        )
        result.scores = report

        if fetched.error:
            progress(f"scores: {fetched.error}")
        if report.failed_trees:
            progress(
                f"scores: {report.failed_trees} tree(s) could not be scored "
                f"because the request carrying their calls failed"
            )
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
        if report.logics:
            applied = {logic.name for rows in report.logics.values() for logic in rows}
            progress(
                f"logics: {len(applied)} distinct logic(s) applied across "
                f"{len(report.logics)} call(s)"
            )
        logger.info(
            "scored %d of %d tree(s)", report.scored_trees, len(report.trees),
            extra={"event": "build.scored", "trees": len(report.trees),
                   "scored_trees": report.scored_trees,
                   "calls": len(call_ids), "scored_calls": len(report.calls)},
        )
        # Asked and unanswered is a failure; asked and answered "nothing to
        # say" is not. The difference is whether anything came back at all.
        if fetched.error and not report.calls:
            return PhaseState.FAILED, fetched.error
        note = f"{report.scored_trees} of {len(report.trees)} tree(s)"
        return PhaseState.DONE, note + (", some batches failed" if fetched.error else "")

    def _identify(self, result, progress: Progress) -> tuple[PhaseState, str]:
        """Attach a card to every number, if this deployment can look one up.

        Runs after the forest is complete and never raises, for the same reason
        the other three do not: the trees are the product and a card is a
        courtesy to whoever reads them, so a directory service that is missing,
        unconfigured or unreachable costs the caller the faces, not a build.

        Every number goes out in one planned batch sequence rather than tree by
        tree. A number appears in many calls and many trees; it is one party
        and one question, and `apply_identities` files the one answer where
        every view can find it.
        """
        if self._identifier is None or not self._identifier.available():
            progress("identities: not configured on this server, skipping")
            return PhaseState.SKIPPED, "not configured on this server"

        numbers = plan_identities(result)
        if not numbers:
            return PhaseState.SKIPPED, "no numbers to look up"

        progress(f"identifying {len(numbers)} number(s)...")
        fetched = self._identifier.identify(numbers)
        book = apply_identities(
            result,
            fetched.cards,
            asked=fetched.asked,
            truncated=fetched.truncated,
            error=fetched.error,
        )
        result.identities = book

        if fetched.error:
            progress(f"identities: {fetched.error}")
        if book.truncated:
            progress(
                f"identities: {book.truncated} number(s) past the cap were skipped"
            )
        if book.unknown_numbers:
            progress(
                f"identities: ignored {book.unknown_numbers} card(s) for number(s) "
                f"that are not in this forest"
            )
        progress(f"identified {len(book.cards)} of {len(numbers)} number(s)")
        logger.info(
            "identified %d of %d number(s)", len(book.cards), len(numbers),
            extra={"event": "build.identified", "numbers": len(numbers),
                   "cards": len(book.cards)},
        )
        if fetched.error and not book.cards:
            return PhaseState.FAILED, fetched.error
        note = f"{len(book.cards)} of {len(numbers)} number(s)"
        return PhaseState.DONE, note + (", some batches failed" if fetched.error else "")

    def _transcribe(self, result, progress: Progress) -> tuple[PhaseState, str]:
        """Attach what was said, if this deployment can fetch it.

        The sweep is capped and deliberately so -- transcribing a whole forest
        up front is a long wait for text nobody has opened yet. Whatever the
        cap left out can still be fetched one call at a time by a reader who
        opens it; see `transcript_for`.
        """
        if self._transcriber is None or not self._transcriber.available():
            progress("transcripts: not configured on this server, skipping")
            return PhaseState.SKIPPED, "not configured on this server"

        call_ids = plan_transcripts(result)
        if not call_ids:
            return PhaseState.SKIPPED, "no calls to transcribe"

        progress(f"transcribing {len(call_ids)} call(s)...")
        fetched = self._transcriber.fetch(call_ids)
        book = apply_transcripts(
            result,
            fetched.items,
            asked=fetched.asked,
            truncated=fetched.truncated,
            error=fetched.error,
        )
        result.transcripts = book

        if fetched.error:
            progress(f"transcripts: {fetched.error}")
        if book.truncated:
            progress(
                f"transcripts: {book.truncated} call(s) past the cap were skipped "
                f"and can be fetched one at a time"
            )
        progress(f"transcribed {len(book.items)} of {len(call_ids)} call(s)")
        logger.info(
            "transcribed %d of %d call(s)", len(book.items), len(call_ids),
            extra={"event": "build.transcribed", "calls": len(call_ids),
                   "transcripts": len(book.items)},
        )
        if fetched.error and not book.items:
            return PhaseState.FAILED, fetched.error
        # The cap is not a failure and never reads as one: what it left out is
        # a click away in the viewer, which is the bargain the cap exists for.
        note = f"{len(book.items)} of {len(call_ids)} call(s)"
        if book.truncated:
            note += f", {book.truncated} past the cap"
        return PhaseState.DONE, note + (", some batches failed" if fetched.error else "")

    def _summarize(self, result, progress: Progress) -> tuple[PhaseState, str]:
        """Attach one sentence per hop, if this deployment can write them.

        Runs after the forest is complete and never raises: the trees are the
        product and a summary is a commentary on them, so a summariser that is
        missing, unconfigured or unreachable costs the caller a paragraph, not
        a build. Whatever went wrong is reported in the progress log, which is
        where the user is already looking.
        """
        if self._summarizer is None or not self._summarizer.available():
            progress("summaries: not configured on this server, skipping")
            return PhaseState.SKIPPED, "not configured on this server"

        hops = plan_hops(result)
        if not hops:
            return PhaseState.SKIPPED, "no hops to summarise"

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
        if summary.error and not summary.sentences:
            return PhaseState.FAILED, summary.error
        note = f"{len(summary.sentences)} of {len(hops)} hop(s)"
        return PhaseState.DONE, note + (", partly failed" if summary.error else "")

    def job(self, job_id: str) -> Job:
        found = self._store.get(job_id)
        if found is None:
            raise JobNotFoundError(job_id)
        return found

    def render(
        self, job_id: str, format_name: str, lang: str = DEFAULT_LANGUAGE,
        live: bool = False,
    ) -> RenderedResult:
        """The result, or -- with `live` -- the forest as it stands right now.

        `live` only ever *adds* an answer where there was a 409 before: a
        finished job still renders its finished result, in every format. It is
        what turns a long build from a progress log into a forest that grows
        while you watch it, and the one thing it must never do is let an
        unfinished forest be mistaken for a finished one -- which is why the
        payload carries `partial` and every view says so.
        """
        job = self.job(job_id)
        if job.status is JobStatus.DONE and job.result is not None:
            return self._renderer.render(job.result, format_name, lang)
        if job.status is JobStatus.ERROR:
            raise ResultNotReadyError(job.error or "build failed")
        if live:
            payload = job.partial_payload()
            if payload is not None:
                return self._renderer.render_live(payload, format_name, lang)
            raise ResultNotReadyError("the build has not produced a layer yet")
        raise ResultNotReadyError(f"job is {job.status.value}, not finished")

    def transcript_for(self, job_id: str, call_id: str) -> dict[str, Any]:
        """One call's transcript, fetched now if this build does not have it.

        The on-demand half of the speech feature. A build's sweep is capped
        because transcribing everything up front is a long wait for text nobody
        has opened; this is the other side of that bargain, and the call a
        reader has just opened is never the one that gets dropped.

        Cached back onto the result, so the second reader to open that call
        pays nothing -- and so a page refreshed after it lands carries it.
        """
        job = self.job(job_id)
        if job.status is not JobStatus.DONE or job.result is None:
            raise ResultNotReadyError(f"job is {job.status.value}, not finished")

        known = set(plan_transcripts(job.result))
        if call_id not in known:
            # Not a 404 on the job -- the job is fine. This is a question about
            # a call that is not in it, which is a bad request.
            raise ResultNotReadyError(f"call {call_id!r} is not in this build")

        book = job.result.transcripts
        if book is not None and call_id in book.items:
            return book.items[call_id].as_dict()

        if self._transcriber is None or not self._transcriber.available():
            raise ResultNotReadyError(
                "transcripts are not configured on this server"
            )

        # cap=False: one id, asked for deliberately. The cap exists to bound a
        # speculative sweep, and this is the opposite of speculative.
        fetched = self._transcriber.fetch([call_id], cap=False)
        transcript = fetched.items.get(call_id)
        if transcript is None:
            raise ResultNotReadyError(
                fetched.error or f"no transcript for call {call_id!r}"
            )

        if book is None:
            book = TranscriptBook(asked=len(known))
            job.result.transcripts = book
        book.add(transcript)
        logger.info(
            "fetched transcript for call %s on demand", call_id,
            extra={"event": "transcript.on_demand", "job_id": job_id,
                   "call_id": call_id},
        )
        return transcript.as_dict()

    def forget(self, job_id: str) -> None:
        self.job(job_id)  # 404 for a job that never existed
        self._store.forget(job_id)
