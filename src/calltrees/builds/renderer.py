"""ResultRenderer: a finished BuildResult, in the format the client asked for.

Rendering itself belongs to the library (`calltrees.render.FORMATS`, every
renderer being `BuildResult -> str`); this class only adds what HTTP needs --
the content type -- so routes never carry a format table of their own.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from calltrees import BuildResult
from calltrees.render import DEFAULT_LANGUAGE, FORMATS, LIVE_FORMATS

from ..exceptions import ResultNotReadyError

__all__ = ["RenderedResult", "ResultRenderer"]


class RenderedResult(NamedTuple):
    body: str
    media_type: str


class ResultRenderer:
    # How each format is labelled on the way out.
    CONTENT_TYPES = {
        "html": "text/html; charset=utf-8",
        "json": "application/json",
        "csv": "text/csv; charset=utf-8",
        "dot": "text/vnd.graphviz; charset=utf-8",
        "tree": "text/plain; charset=utf-8",
        "unicode": "text/plain; charset=utf-8",
    }

    def render(
        self, result: BuildResult, format_name: str, lang: str = DEFAULT_LANGUAGE
    ) -> RenderedResult:
        return RenderedResult(
            body=FORMATS[format_name](result, lang),
            media_type=self.CONTENT_TYPES[format_name],
        )

    def render_live(
        self, payload: dict[str, Any], format_name: str,
        lang: str = DEFAULT_LANGUAGE,
    ) -> RenderedResult:
        """A forest that is still growing, from the snapshot taken of it.

        Only html and json: the rest would need a result to walk, and asking
        for one of them mid-build is a 409 rather than a surprise, because the
        answer would otherwise look like a finished CSV of half a forest.
        """
        render = LIVE_FORMATS.get(format_name)
        if render is None:
            raise ResultNotReadyError(
                f"a build in progress can only be rendered as "
                f"{' or '.join(sorted(LIVE_FORMATS))}, not {format_name}"
            )
        return RenderedResult(
            body=render(payload, lang),
            media_type=self.CONTENT_TYPES[format_name],
        )
