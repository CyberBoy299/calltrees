"""calltrees -- build call trees from call detail records.

Given seed numbers and a time range, link calls into trees that either
converge on a number (who fed into it) or diverge from one (how it spread).
A wide range can surface several unrelated trees per seed, not just one.

    from calltrees import TreeParams, build_trees, LocalCallSource, load_calls
    from calltrees.render import render_text

    report = load_calls("records.json", minimal_call_length=30)
    params = TreeParams(
        start_time="2026-07-20T11:55:00Z",
        end_time="2026-07-20T12:05:00Z",
        time_difference_between_calls=300,
        phone_numbers_expansion=["+15550100001"],
        is_tree_up=True,
        max_layers=4,
        fan_out_limit=25,
    )
    print(render_text(build_trees(LocalCallSource(report.calls), params)))

Standard library only, so it runs on a bare Python 3.11 with no installs.
"""

from __future__ import annotations

__version__ = "1.0.0"

from .engine.builder import BuildResult, Forest, build_trees
from .engine.config import AppConfig, SourceConfig
from .engine.domain import (
    DEFAULT_MAX_CALL_DURATION,
    Call,
    FieldMap,
    Lookup,
    Tree,
    TreeNode,
    TreeParams,
)
from .engine.errors import (
    CallTreesError,
    ConfigError,
    RateLimited,
    RecordError,
    SourceError,
)
from .engine.linking import is_root_call, links, pivot, search_bounds
from .engine.metrics import ForestMetrics, measure
from .engine.parsing import (
    ParseReport,
    load_calls,
    normalize_number,
    parse_records,
    to_epoch,
)
from .engine.source_factory import make_source, say_rejections
from .engine.sources import (
    AdaptiveLimiter,
    CallSource,
    LocalCallSource,
    PrefixRoute,
    RemoteCallSource,
    RoutingCallSource,
    http_json_fetcher,
)

__all__ = [
    "__version__",
    # models
    "Call", "FieldMap", "Lookup", "TreeNode", "Tree", "TreeParams",
    "DEFAULT_MAX_CALL_DURATION",
    # building
    "build_trees", "BuildResult", "Forest",
    # linking
    "links", "pivot", "is_root_call", "search_bounds",
    # parsing
    "load_calls", "parse_records", "normalize_number", "to_epoch", "ParseReport",
    # sources
    "CallSource", "LocalCallSource", "RemoteCallSource", "RoutingCallSource",
    "PrefixRoute", "AdaptiveLimiter", "http_json_fetcher", "make_source",
    "say_rejections",
    # metrics
    "measure", "ForestMetrics",
    # config
    "AppConfig", "SourceConfig",
    # errors
    "CallTreesError", "ConfigError", "RecordError", "SourceError", "RateLimited",
]
