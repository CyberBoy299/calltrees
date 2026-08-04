"""ResultRenderer: a finished BuildResult, in the format the client asked for.

Rendering itself belongs to the library (`calltrees.render.FORMATS`, every
renderer being `BuildResult -> str`); this class only adds what HTTP needs --
the content type -- so routes never carry a format table of their own.
"""

from __future__ import annotations

from typing import NamedTuple

from calltrees import BuildResult
from calltrees.render import DEFAULT_LANGUAGE, FORMATS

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
