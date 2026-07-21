"""Server-sent events for a running job.

Polling GET /builds/{id} works just as well; this exists so a long build feels
alive in the UI without a tight poll loop. The stream replays progress lines
already buffered, follows new ones, and closes with a `done` or `error` event.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from fastapi import Request

from ..jobs import Job, JobStatus

__all__ = ["JobEventStream"]

FINISHED = (JobStatus.DONE.value, JobStatus.ERROR.value)


class JobEventStream:
    def __init__(self, job: Job, request: Request, poll_interval: float = 0.25):
        self._job = job
        self._request = request
        self._poll_interval = poll_interval

    async def events(self) -> AsyncIterator[str]:
        sent = 0
        while True:
            if await self._request.is_disconnected():
                return

            snapshot = self._job.snapshot()
            lines = snapshot["progress"]
            while sent < len(lines):
                yield self._event("progress", lines[sent])
                sent += 1

            if snapshot["status"] in FINISHED:
                yield self._event(snapshot["status"], snapshot["error"] or "ok")
                return

            await asyncio.sleep(self._poll_interval)

    @staticmethod
    def _event(name: str, data: str) -> str:
        return f"event: {name}\ndata: {data}\n\n"
