"""Standalone interactive HTML.

The markup and the viewer live in assets/ rather than in Python strings, so
the page can be edited and previewed on its own. This module only inlines
them, producing one self-contained file with no external requests -- which
matters in a locked-down environment where a CDN is not reachable anyway.

The page is translated, and its own labels live in viewer.js next to the code
that writes them -- not here. All this module does is name the language: the
document's `lang` and `dir` attributes, the default title, and the third
argument to renderViewer(). Direction follows from the language rather than
being a separate switch, so there is one thing to get right and one to test.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..engine.builder import BuildResult
from ..engine.metrics import measure

__all__ = [
    "render_html", "render_html_payload", "ASSETS", "LANGUAGES", "DEFAULT_LANGUAGE",
]

ASSETS = Path(__file__).resolve().parent / "assets"
TEMPLATE = ASSETS / "template.html"
VIEWER = ASSETS / "viewer.js"

DATA_MARK = "/*__DATA__*/ null"
VIEWER_MARK = "/*__VIEWER__*/"

DEFAULT_LANGUAGE = "en"

# Everything language-dependent about the shell, in one table. Adding a
# language is a row here plus a dictionary in viewer.js.
LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"dir": "ltr", "title": "Call trees"},
    "he": {"dir": "rtl", "title": "עצי שיחות"},
}


def render_html(result: BuildResult, title: str | None = None,
                with_metrics: bool = True, lang: str = DEFAULT_LANGUAGE) -> str:
    """One self-contained page. `title` overrides the language's default."""
    payload = result.as_dict()
    if with_metrics:
        payload["metrics"] = measure(result).as_dict()
    return render_html_payload(payload, title=title, lang=lang)


def render_html_payload(payload: dict[str, Any], title: str | None = None,
                        lang: str = DEFAULT_LANGUAGE) -> str:
    """The same page, from a payload someone already built.

    The seam a *live* build needs: while a forest is still growing, what exists
    is a snapshot taken layer by layer (`BuildResult.as_dict()` at that moment)
    rather than a result to walk again. Both paths meet here, so there is one
    page and one viewer, however the data was arrived at.
    """
    locale = LANGUAGES.get(lang) or LANGUAGES[DEFAULT_LANGUAGE]
    if lang not in LANGUAGES:
        lang = DEFAULT_LANGUAGE

    template = TEMPLATE.read_text(encoding="utf-8")
    for mark in (DATA_MARK, VIEWER_MARK):
        if mark not in template:
            raise ValueError(f"{TEMPLATE.name} is missing the {mark!r} marker")

    encoded = json.dumps(payload, ensure_ascii=False)
    # A literal </script> inside the data would close the tag early.
    encoded = encoded.replace("</", "<\\/")

    return (
        template
        .replace(VIEWER_MARK, VIEWER.read_text(encoding="utf-8"))
        .replace(DATA_MARK, encoded)
        .replace("__LANG__", lang)
        .replace("__DIR__", locale["dir"])
        .replace("__TITLE__", title if title is not None else locale["title"])
    )
