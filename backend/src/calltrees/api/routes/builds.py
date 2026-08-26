"""Builds, as background jobs.

A build against a rate-limited service can take a while -- it is batched,
paced and retried -- so the API never blocks on one. POST creates a job and
returns immediately; the client polls (or subscribes to the SSE stream) and
fetches the rendered result when the job reports `done`.

Configuration is resolved synchronously in POST, so a bad service name or a
nonsensical parameter comes back as a 400 rather than as a job that fails a
moment later. Every failure path is an exception (`ConfigError`,
`JobNotFoundError`, `ResultNotReadyError`) translated in api/errors.py --
routes stay a straight line.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse

from ..dependencies import BuildsDep
from ..schemas import BuildCreated, BuildRequest, FormatName, JobView, LangName
from ..streams import JobEventStream

router = APIRouter(tags=["builds"])


@router.post("/builds", response_model=BuildCreated, status_code=202)
def create_build(payload: BuildRequest, builds: BuildsDep) -> BuildCreated:
    job = builds.submit(payload)
    return BuildCreated(id=job.id, status=job.status.value)


@router.get("/builds/{job_id}", response_model=JobView)
def get_build(job_id: str, builds: BuildsDep) -> JobView:
    return JobView(**builds.job(job_id).snapshot())


@router.get("/builds/{job_id}/result")
def get_result(
    job_id: str,
    builds: BuildsDep,
    format: Annotated[FormatName, Query(description="Output format")] = "json",
    lang: Annotated[
        LangName,
        Query(description="Language of the HTML page's own labels; sets its "
                          "lang/dir too. Ignored by the data formats."),
    ] = "en",
    live: Annotated[
        bool,
        Query(description="Render the forest as it stands right now rather than "
                          "409-ing while the build runs. html and json only; the "
                          "payload carries partial: true, and every view says so. "
                          "A finished job ignores this and renders its result."),
    ] = False,
) -> Response:
    rendered = builds.render(job_id, format, lang, live=live)
    return Response(content=rendered.body, media_type=rendered.media_type)


@router.get("/builds/{job_id}/transcript/{call_id}")
def get_transcript(job_id: str, call_id: str, builds: BuildsDep) -> dict:
    """What was said on one call, fetched now if this build does not have it.

    The on-demand half of the speech feature: a build's sweep is capped, and a
    reader who opens a call the sweep did not cover asks for that one here.
    """
    return builds.transcript_for(job_id, call_id)


@router.get("/builds/{job_id}/stream")
async def stream_progress(
    request: Request, job_id: str, builds: BuildsDep
) -> StreamingResponse:
    """Server-sent events: each progress line as it is produced, then the end state."""
    stream = JobEventStream(builds.job(job_id), request)
    return StreamingResponse(
        stream.events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete("/builds/{job_id}", status_code=204)
def forget_build(job_id: str, builds: BuildsDep) -> Response:
    builds.forget(job_id)
    return Response(status_code=204)
