"""BuildResolver: which strategy does this request call for?"""

from __future__ import annotations

from collections.abc import Sequence

from calltrees import ConfigError

from ..api.schemas import BuildRequest
from ..jobs import JobStore
from ..registry import ProviderCatalog
from .strategies import (
    AdHocSourceStrategy,
    InlineRecordsStrategy,
    PresetStrategy,
    PreviousBuildStrategy,
    SourceStrategy,
)

__all__ = ["BuildResolver"]


class BuildResolver:
    def __init__(self, strategies: Sequence[SourceStrategy]):
        self._strategies = list(strategies)

    @classmethod
    def default(
        cls, catalog: ProviderCatalog, store: JobStore | None = None
    ) -> BuildResolver:
        """The four ways a request can supply calls, in match order.

        `store` is what lets a request re-run on an earlier build's calls.
        Optional so every existing caller -- tests included -- still gets the
        three that need nothing but a catalog.
        """
        strategies: list[SourceStrategy] = [
            PresetStrategy(catalog),
            AdHocSourceStrategy(),
            InlineRecordsStrategy(),
        ]
        if store is not None:
            strategies.append(PreviousBuildStrategy(store))
        return cls(strategies)

    def strategy_for(self, request: BuildRequest) -> SourceStrategy:
        for strategy in self._strategies:
            if strategy.claims(request):
                return strategy
        # BuildRequest's validator enforces exactly one source, so this is
        # only reachable if a new request shape lands without a strategy.
        raise ConfigError("request matches no known way of supplying calls")
