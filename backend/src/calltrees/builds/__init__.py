"""Turning a BuildRequest into a finished, rendered build.

Split by responsibility:

    strategies.py   one class per way a request can supply calls
                    (registry preset / ad-hoc source / inline records)
    resolver.py     picks the strategy a request calls for
    renderer.py     BuildResult + format name -> body + content type
    service.py      BuildService -- the facade the routes talk to

To support a new way of supplying calls, add a SourceStrategy and register it
in BuildResolver.default(); nothing else changes.
"""

from .build_service import BuildService
from .renderer import RenderedResult, ResultRenderer
from .resolver import BuildResolver
from .strategies import (
    AdHocSourceStrategy,
    InlineRecordsStrategy,
    PresetStrategy,
    SourceStrategy,
)

__all__ = [
    "AdHocSourceStrategy",
    "BuildResolver",
    "BuildService",
    "InlineRecordsStrategy",
    "PresetStrategy",
    "RenderedResult",
    "ResultRenderer",
    "SourceStrategy",
]
