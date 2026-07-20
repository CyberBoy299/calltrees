"""Output formats.

Every renderer takes a BuildResult and returns a string, so the CLI can treat
them uniformly and callers can write the result wherever they like.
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

# Formats that default to a file when no --out is given. Only HTML: csv and dot
# are text, and defaulting them to a file would break `... --format csv > out.csv`.
FILE_FORMATS = {"html"}

DEFAULT_EXTENSIONS = {
    "tree": ".txt", "unicode": ".txt", "json": ".json",
    "csv": ".csv", "dot": ".dot", "html": ".html",
}

__all__ = [
    "FORMATS", "FILE_FORMATS", "DEFAULT_EXTENSIONS",
    "render_text", "render_tree", "render_metrics",
    "render_json", "render_csv", "render_dot", "render_html",
]
