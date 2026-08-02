"""One strategy per way a BuildRequest can supply calls.

Each strategy answers two questions: what AppConfig does this request describe
(`resolve`, called synchronously so bad input fails the POST), and where do
its calls actually come from (`create_source`, called later on the worker
thread).

Resolution order for the field mapping is the whole point of the registry:

    the service's own FieldMap  ->  per-request overrides

so a service whose rows say `a_number` / `b_number` is described once in the
registry, and a caller only names the differences when a particular query
needs them.

Everything below composes library functions -- `make_source`, `parse_records`
-- rather than reimplementing any of them.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import replace

from calltrees import (
    AdaptiveLimiter,
    AppConfig,
    CallSource,
    FieldMap,
    LocalCallSource,
    PrefixRoute,
    RecordError,
    RoutingCallSource,
    SourceConfig,
    TreeParams,
    make_source,
    parse_records,
    say_rejections,
)

from ..api.schemas import BuildRequest
from ..registry import CdrProvider, ProviderCatalog

__all__ = [
    "AdHocSourceStrategy",
    "InlineRecordsStrategy",
    "PresetStrategy",
    "SourceStrategy",
]

Progress = Callable[[str], None]

# Stand-in path for the inline-records case, so the AppConfig is still a valid
# "file" source even though nothing is read from disk.
INLINE = "<inline records>"


class SourceStrategy(ABC):
    """How one kind of BuildRequest supplies its calls."""

    @abstractmethod
    def claims(self, request: BuildRequest) -> bool:
        """Is this the strategy for this request?"""

    @abstractmethod
    def resolve(self, request: BuildRequest) -> AppConfig:
        """The validated AppConfig this request describes.

        Raises ConfigError (a CallTreesError) for an unknown service or
        invalid parameters, which the API turns into a 4xx before any job
        is created.
        """

    def create_source(
        self, request: BuildRequest, config: AppConfig, progress: Progress
    ) -> CallSource:
        """The CallSource to build from. Runs on the worker thread."""
        return make_source(config, progress)

    # -- shared helpers ------------------------------------------------------

    @staticmethod
    def _merged_fields(base: FieldMap, request: BuildRequest) -> FieldMap:
        overrides = request.fields.overrides() if request.fields else {}
        return replace(base, **overrides) if overrides else base

    @staticmethod
    def _config(request: BuildRequest, source: SourceConfig, fields: FieldMap) -> AppConfig:
        params = TreeParams(**request.params.model_dump())
        config = AppConfig(params=params, fields=fields, source=source)
        config.validate()
        return config


class PresetStrategy(SourceStrategy):
    """`{"provider": "acme-cdr", ...}` -- a name from the catalog, the normal path.

    Pacing is shared PER ENDPOINT, not per build: every build hitting the same
    URL draws from one AdaptiveLimiter, so concurrent jobs together stay under
    that endpoint's ceiling instead of each pacing itself and collectively
    tripping it. (The result cache stays per build -- its exactness depends on
    each build's own time bounds.)

    A routed provider partitions one database across several endpoints by phone
    prefix; it becomes a RoutingCallSource wrapping one RemoteCallSource per
    route, each with its own endpoint-keyed limiter. Numbers no route serves
    are reported through the build's progress and left unexpanded rather than
    failing the job -- see RoutingCallSource.
    """

    def __init__(self, catalog: ProviderCatalog):
        self._catalog = catalog
        self._limiters: dict[str, AdaptiveLimiter] = {}
        self._lock = threading.Lock()

    def claims(self, request: BuildRequest) -> bool:
        return request.provider is not None

    def resolve(self, request: BuildRequest) -> AppConfig:
        assert request.provider is not None
        provider = self._catalog.get(request.provider)
        fields = self._merged_fields(provider.fields, request)
        # A routed provider has no single source; its routes share these fields
        # and params, so the first route stands in for AppConfig validation --
        # the real per-endpoint sources are assembled in create_source.
        source = provider.source or provider.routes[0].source
        return self._config(request, source, fields)

    def create_source(
        self, request: BuildRequest, config: AppConfig, progress: Progress
    ) -> CallSource:
        assert request.provider is not None
        provider = self._catalog.get(request.provider)
        if provider.is_routed:
            return self._routing_source(provider, config, progress)
        return self._one_source(config.source, config, progress)

    def _routing_source(
        self, provider: CdrProvider, config: AppConfig, progress: Progress
    ) -> RoutingCallSource:
        routes: list[PrefixRoute] = []
        default: CallSource | None = None
        for route in provider.routes:
            child = self._one_source(route.source, config, progress)
            if route.is_default:
                default = child
            else:
                routes.append(PrefixRoute(prefixes=route.prefixes, source=child))
        return RoutingCallSource(routes, default=default, progress=progress)

    def _one_source(
        self, source: SourceConfig, config: AppConfig, progress: Progress
    ) -> CallSource:
        """One child source, built from `config`'s params/fields but this source."""
        one = config if config.source is source else replace(config, source=source)
        if source.type != "http":
            return make_source(one, progress)
        return make_source(one, progress, limiter=self._limiter_for(source))

    def _limiter_for(self, source: SourceConfig) -> AdaptiveLimiter:
        key = source.url or source.path or ""
        with self._lock:
            if key not in self._limiters:
                self._limiters[key] = AdaptiveLimiter(
                    start_rate=source.start_rate, max_rate=source.max_rate
                )
            return self._limiters[key]


class AdHocSourceStrategy(SourceStrategy):
    """`{"source": {...}, ...}` -- a target not in the registry."""

    def claims(self, request: BuildRequest) -> bool:
        return request.source is not None

    def resolve(self, request: BuildRequest) -> AppConfig:
        assert request.source is not None
        source = SourceConfig(**request.source.model_dump())
        fields = self._merged_fields(FieldMap(), request)
        return self._config(request, source, fields)


class InlineRecordsStrategy(SourceStrategy):
    """`{"records": [...], ...}` -- rows supplied in the request body."""

    def claims(self, request: BuildRequest) -> bool:
        return request.records is not None

    def resolve(self, request: BuildRequest) -> AppConfig:
        source = SourceConfig(type="file", path=INLINE)
        fields = self._merged_fields(FieldMap(), request)
        return self._config(request, source, fields)

    def create_source(
        self, request: BuildRequest, config: AppConfig, progress: Progress
    ) -> CallSource:
        records = request.records or []
        report = parse_records(records, config.fields, config.params.minimal_call_length)
        progress(f"parsed {len(records)} inline record(s): {report.summary()}")
        say_rejections(progress, report)
        if not report.calls:
            raise RecordError(
                "no usable records: every row was rejected -- check the field mapping"
            )
        return LocalCallSource(report.calls)
