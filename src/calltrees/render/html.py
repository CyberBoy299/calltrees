"""Standalone interactive HTML.

The markup and the viewer live in assets/ rather than in Python strings, so
the page can be edited and previewed on its own. This module only inlines
them, producing one self-contained file with no external requests -- which
matters in a locked-down environment where a CDN is not reachable anyway.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..engine.builder import BuildResult
from ..engine.metrics import measure

__all__ = ["render_html", "ASSETS"]

ASSETS = Path(__file__).resolve().parent / "assets"
TEMPLATE = ASSETS / "template.html"
VIEWER = ASSETS / "viewer.js"

DATA_MARK = "/*__DATA__*/ null"
VIEWER_MARK = "/*__VIEWER__*/"


def render_html(result: BuildResult, title: str = "Call trees",
                with_metrics: bool = True) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    for mark in (DATA_MARK, VIEWER_MARK):
        if mark not in template:
            raise ValueError(f"{TEMPLATE.name} is missing the {mark!r} marker")

    payload = result.as_dict()
    if with_metrics:
        payload["metrics"] = measure(result).as_dict()

    encoded = json.dumps(payload, ensure_ascii=False)
    # A literal </script> inside the data would close the tag early.
    encoded = encoded.replace("</", "<\\/")

    return (
        template
        .replace(VIEWER_MARK, VIEWER.read_text(encoding="utf-8"))
        .replace(DATA_MARK, encoded)
        .replace("__TITLE__", title)
    )
