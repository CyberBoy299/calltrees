"""Output formats.

Every renderer takes a BuildResult and returns a string, so the service can
treat them uniformly and callers can write the result wherever they like.
"""

from .html import render_html
from .structured import render_csv, render_dot, render_json
from .text import render_metrics, render_text, render_tree

FORMATS = {
    "tree": lambda result: render_text(result, style="ascii"),
    "unicode": lambda result: render_text(result, style="unicode"),
    "json": render_json,
    "csv": render_csv,
    "dot": render_dot,
    "html": render_html,
}

__all__ = [
    "FORMATS",
    "render_text", "render_tree", "render_metrics",
    "render_json", "render_csv", "render_dot", "render_html",
]
