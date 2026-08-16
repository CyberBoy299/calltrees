"""Output formats.

Every renderer takes a BuildResult and a language, and returns a string, so
the service can treat them uniformly and callers can write the result wherever
they like. Only the HTML page has prose to translate; the rest carry data and
ignore the language, but they take it so there is one signature and one call
site rather than a special case for html.
"""

import json as _json

from .html import DEFAULT_LANGUAGE, LANGUAGES, render_html, render_html_payload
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

# The two formats a forest that is still growing can be served in. The others
# would need a BuildResult to walk, and a live snapshot is a payload -- see
# render_html_payload. Two is enough: the page is what a person watches, and
# the JSON is what the page is refreshed from once it is on screen.
LIVE_FORMATS = {
    "html": lambda payload, lang=DEFAULT_LANGUAGE: render_html_payload(
        payload, lang=lang
    ),
    "json": lambda payload, lang=DEFAULT_LANGUAGE: _json.dumps(
        payload, indent=2, ensure_ascii=False
    ),
}

__all__ = [
    "DEFAULT_LANGUAGE", "FORMATS", "LANGUAGES", "LIVE_FORMATS",
    "render_text", "render_tree", "render_metrics",
    "render_json", "render_csv", "render_dot", "render_html",
    "render_html_payload",
]
