"""Tree scoring: a score per call from an external service, folded per tree.

The service takes call ids and returns a score for each. This package sends
the ids a finished forest contains, and `engine/scores.py` turns the flat
answer back into one number per tree -- which the views then sort by and
colour with.

**Off unless switched on.** Three independent switches, outermost first, so the
feature can be hidden completely or turned off at any level:

1. `config/scoring.json` absent, or `"enabled": false` -> off for the
   deployment, and `GET /api/health` says so, so the UI hides the control.
2. `"score": false` on a build request (the default) -> off for that build.
3. No scores in the result -> the views render no colours and no ordering
   change at all.

One switch fewer than layer summaries, because this speaks plain HTTP over
`urllib` and has no optional SDK that could be missing.

Kept in its own package for the same reason `llm/` is: it is a service concern
that talks to the network, and the engine must not grow one. The engine's
`scores.py` holds the pure planning and folding; nothing here is imported by
it, and the arrow never points back.
"""

from .client import CallScorer, ScoreFetch
from .config import (
    RequestShape,
    ResponseShape,
    ScoringConfig,
    ScoringConfigLoader,
    load_scoring_config,
    load_scoring_config_or_disable,
)

__all__ = [
    "CallScorer",
    "RequestShape",
    "ResponseShape",
    "ScoreFetch",
    "ScoringConfig",
    "ScoringConfigLoader",
    "load_scoring_config",
    "load_scoring_config_or_disable",
]
