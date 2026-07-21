"""BuildResolver: which strategy does this request call for?"""

from __future__ import annotations

from collections.abc import Sequence

from calltrees import ConfigError

from ..api.schemas import BuildRequest
from ..registry import ServiceRegistry
from .strategies import (
    AdHocSourceStrategy,
    InlineRecordsStrategy,
    PresetStrategy,
    SourceStrategy,
)

__all__ = ["BuildResolver"]


class BuildResolver:
    def __init__(self, strategies: Sequence[SourceStrategy]):
        self._strategies = list(strategies)

    @classmethod
    def default(cls, registry: ServiceRegistry) -> BuildResolver:
        """The three ways a request can supply calls, in match order."""
        return cls(
            [
                PresetStrategy(registry),
                AdHocSourceStrategy(),
                InlineRecordsStrategy(),
            ]
        )

    def strategy_for(self, request: BuildRequest) -> SourceStrategy:
        for strategy in self._strategies:
            if strategy.claims(request):
                return strategy
        # BuildRequest's validator enforces exactly one source, so this is
        # only reachable if a new request shape lands without a strategy.
        raise ConfigError("request matches no known way of supplying calls")
