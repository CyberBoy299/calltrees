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
    SourceConfig,
    TreeParams,
    make_source,
    parse_records,
)
from calltrees.errors import RecordError

from ..api.schemas import BuildRequest
from ..registry import ServiceRegistry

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
    """`{"service": "acme-cdr", ...}` -- a name from the registry, the normal path.

    Pacing is shared PER PROVIDER, not per build: every build against the same
    preset draws from one AdaptiveLimiter, so four concurrent jobs together
    stay under that provider's ceiling instead of each pacing itself and
    collectively tripping it. (The result cache stays per build -- its
    exactness depends on each build's own time bounds.)
    """

    def __init__(self, registry: ServiceRegistry):
        self._registry = registry
        self._limiters: dict[str, AdaptiveLimiter] = {}
        self._lock = threading.Lock()

    def claims(self, request: BuildRequest) -> bool:
        return request.service is not None

    def resolve(self, request: BuildRequest) -> AppConfig:
        assert request.service is not None
        preset = self._registry.get(request.service)
        fields = self._merged_fields(preset.fields, request)
        return self._config(request, preset.source, fields)

    def create_source(
        self, request: BuildRequest, config: AppConfig, progress: Progress
    ) -> CallSource:
        assert request.service is not None
        if config.source.type != "http":
            return make_source(config, progress)
        return make_source(config, progress, limiter=self._limiter_for(request.service))

    def _limiter_for(self, name: str) -> AdaptiveLimiter:
        with self._lock:
            if name not in self._limiters:
                source = self._registry.get(name).source
                self._limiters[name] = AdaptiveLimiter(
                    start_rate=source.start_rate, max_rate=source.max_rate
                )
            return self._limiters[name]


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
        for error in report.errors[:5]:
            progress(f"  rejected: {error}")
        if len(report.errors) > 5:
            progress(f"  ... and {len(report.errors) - 5} more")
        if not report.calls:
            raise RecordError(
                "no usable records: every row was rejected -- check the field mapping"
            )
        return LocalCallSource(report.calls)
