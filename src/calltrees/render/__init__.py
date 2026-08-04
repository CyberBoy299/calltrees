"""Output formats.

Every renderer takes a BuildResult and a language, and returns a string, so
the service can treat them uniformly and callers can write the result wherever
they like. Only the HTML page has prose to translate; the rest carry data and
ignore the language, but they take it so there is one signature and one call
site rather than a special case for html.
"""

from .html import DEFAULT_LANGUAGE, LANGUAGES, render_html
from .structured import render_csv, render_dot, render_json
from .text import render_metrics, render_text, render_tree

FORMATS = {
    "tree": lambda result, lang=DEFAULT_LANGUAGE: render_text(result, style="ascii"),
    "unicode": lambda result, lang=DEFAULT_LANGUAGE: render_text(result, style="unicode"),
    "json": lambda result, lang=DEFAULT_LANGUAGE: render_json(result),
    "csv": lambda result, lang=DEFAULT_LANGUAGE: render_csv(result),
    "dot": lambda result, lang=DEFAULT_LANGUAGE: render_dot(result),
    "html": lambda result, lang=DEFAULT_LANGUAGE: render_html(result, lang=lang),
}

__all__ = [
    "DEFAULT_LANGUAGE", "FORMATS", "LANGUAGES",
    "render_text", "render_tree", "render_metrics",
    "render_json", "render_csv", "render_dot", "render_html",
]
