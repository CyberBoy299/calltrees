"""One strategy per way a BuildRequest can supply calls.

Each strategy answers two questions: what AppConfig does this request describe
(`resolve`, called synchronously so bad input fails the POST), and where do
its calls actually come from (`create_source`, called later on the worker
thread).

Four of them now, and the fourth is the odd one: `PreviousBuildStrategy` takes
its calls from a build that already ran. Everything downstream is unchanged --
it is a `CallSource` like any other, the builder cannot tell the difference --
which is the whole reason it is a strategy rather than a second pipeline that
would have to be kept in step with this one.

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
    Call,
    CallSource,
    ConfigError,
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
from ..jobs import JobStatus, JobStore
from ..registry import CdrProvider, ProviderCatalog

__all__ = [
    "AdHocSourceStrategy",
    "InlineRecordsStrategy",
    "PresetStrategy",
    "PreviousBuildStrategy",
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


class PreviousBuildStrategy(SourceStrategy):
    """`{"from_build": "<job id>", ...}` -- run again on calls already fetched.

    Why this exists
    ---------------
    Most of what an analyst does after a build is not a different question, it
    is the same question asked slightly differently: a wider linking window,
    a shape filter, the other direction, scores this time. Every one of those
    used to mean fetching the same calls from the provider again -- minutes of
    rate-limited traffic to re-derive rows we were still holding.

    So the calls become a `LocalCallSource` and the build runs exactly as it
    always does: same builder, same linking rule, same commentaries, same
    output. Nothing downstream knows or needs to know. A re-run costs no
    provider traffic and finishes in milliseconds.

    What it cannot do, and says so
    ------------------------------
    Only the calls that build KEPT are here -- the ones that ended up in a
    tree. Widening the time range, raising `max_layers`, or seeding a number
    the first build never reached cannot conjure data that was never fetched:
    the re-run is honest about what it has, and finds less rather than
    pretending. That is the trade, and it is the right way round -- an analyst
    exploring a result wants the loop short, and a genuinely new question is a
    genuinely new build.

    The job must be finished. A build still running has a growing set of calls,
    and a re-run against a moving dataset would be reproducible by nobody.
    """

    def __init__(self, store: JobStore):
        self._store = store

    def claims(self, request: BuildRequest) -> bool:
        return request.from_build is not None

    def resolve(self, request: BuildRequest) -> AppConfig:
        assert request.from_build is not None
        self._calls_of(request.from_build)   # fail the POST, not the job
        source = SourceConfig(type="file", path=f"<build {request.from_build}>")
        fields = self._merged_fields(FieldMap(), request)
        return self._config(request, source, fields)

    def create_source(
        self, request: BuildRequest, config: AppConfig, progress: Progress
    ) -> CallSource:
        assert request.from_build is not None
        calls = self._calls_of(request.from_build)
        progress(
            f"re-running on {len(calls)} call(s) already fetched by build "
            f"{request.from_build} -- no provider traffic"
        )
        return LocalCallSource(calls)

    def _calls_of(self, job_id: str) -> list[Call]:
        job = self._store.get(job_id)
        if job is None:
            # A ConfigError, not a JobNotFoundError: the id is an INPUT to this
            # request, and a bad input is a 400. 404 would say this request's
            # own job is missing, which it is not -- it does not exist yet.
            raise ConfigError(
                f"from_build: no build {job_id!r} -- it may have expired"
            )
        if job.status is not JobStatus.DONE or job.result is None:
            raise ConfigError(
                f"from_build: build {job_id!r} is {job.status.value}, not finished"
            )
        # Distinct: one call reached under two seeds is one call, and handing
        # the source two copies would double every count downstream.
        seen: set[str] = set()
        calls: list[Call] = []
        for node in job.result.walk():
            if node.call.call_id not in seen:
                seen.add(node.call.call_id)
                calls.append(node.call)
        if not calls:
            raise ConfigError(
                f"from_build: build {job_id!r} found no calls to run again"
            )
        return calls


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
        report = parse_records(
            records, config.fields, config.params.minimal_call_length,
            maximal_call_length=config.params.maximal_call_length,
        )
        progress(f"parsed {len(records)} inline record(s): {report.summary()}")
        say_rejections(progress, report)
        if not report.calls:
            raise RecordError(
                "no usable records: every row was rejected -- check the field mapping"
            )
        return LocalCallSource(report.calls)
