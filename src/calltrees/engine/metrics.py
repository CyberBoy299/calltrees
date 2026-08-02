"""Summary statistics over a built forest.

Separate from building so the traversal stays lean, and separate from
rendering so every output format reports the same numbers.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from .builder import BuildResult
from .domain import TreeNode

__all__ = ["ForestMetrics", "measure", "propagation_delays", "hub_numbers"]


def _pairs(result: BuildResult) -> Iterator[tuple[TreeNode, TreeNode]]:
    for node in result.walk():
        for child in node.children:
            yield node, child


def propagation_delays(result: BuildResult) -> list[float]:
    """Gap in seconds between a parent call and each child that follows it.

    Negative where the calls overlapped -- the child was already running when
    the parent began, which the linking rule allows on purpose.
    """
    delays = []
    for parent, child in _pairs(result):
        if result.params.is_tree_up:
            delays.append(parent.call.start - child.call.end)
        else:
            delays.append(child.call.start - parent.call.end)
    return delays


def hub_numbers(result: BuildResult, top: int = 5) -> list[tuple[str, int]]:
    """Numbers appearing on the most calls.

    A number far above the rest is usually infrastructure -- a call centre,
    voicemail, an IVR -- rather than a participant, and is the usual reason a
    forest explodes. Worth checking before trusting a wide tree.
    """
    counter: Counter[str] = Counter()
    for node in result.walk():
        counter[node.call.caller] += 1
        counter[node.call.receiver] += 1
    return counter.most_common(top)


@dataclass
class ForestMetrics:
    calls: int = 0
    trees: int = 0
    roots: int = 0
    seeds: int = 0
    depth: int = 0
    unique_numbers: int = 0
    truncated_nodes: int = 0
    trees_filtered: int = 0
    cross_links: int = 0
    roots_merged: int = 0
    repeated_calls: int = 0
    per_layer: dict[int, int] = field(default_factory=dict)
    span_seconds: float = 0.0
    total_talk_seconds: float = 0.0
    median_call_seconds: float = 0.0
    median_delay_seconds: float | None = None
    max_delay_seconds: float | None = None
    overlapping_links: int = 0
    hubs: list[tuple[str, int]] = field(default_factory=list)

    def as_dict(self) -> dict:
        payload = dict(self.__dict__)
        payload["per_layer"] = {str(k): v for k, v in self.per_layer.items()}
        payload["hubs"] = [{"number": n, "calls": c} for n, c in self.hubs]
        return payload

    def lines(self) -> list[str]:
        """Human-readable summary, used by the text renderer."""
        out = [
            f"calls            {self.calls}",
            f"trees            {self.trees} from {self.seeds} seed(s), "
            f"{self.roots} root call(s)",
            f"depth            {self.depth} tier(s)",
            f"unique numbers   {self.unique_numbers}",
            "per layer        " + ", ".join(
                f"L{layer}:{count}" for layer, count in sorted(self.per_layer.items())
            ),
            f"time span        {_hms(self.span_seconds)}",
            f"total talk time  {_hms(self.total_talk_seconds)}",
            f"median call      {_hms(self.median_call_seconds)}",
        ]
        if self.median_delay_seconds is not None:
            out.append(f"median relay gap {_hms(self.median_delay_seconds)}")
            out.append(f"longest gap      {_hms(self.max_delay_seconds or 0)}")
        if self.overlapping_links:
            out.append(f"overlapping links {self.overlapping_links}")
        if self.roots_merged:
            out.append(f"roots merged     {self.roots_merged} "
                       f"(root calls folded into a tree already growing)")
        if self.cross_links:
            out.append(f"cross links      {self.cross_links} "
                       f"(calls reached from more than one parent, kept once)")
        if self.repeated_calls:
            out.append(f"repeated calls   {self.repeated_calls} "
                       f"(same pair speaking more than once in one tree)")
        if self.truncated_nodes:
            out.append(f"truncated nodes  {self.truncated_nodes} (hit fan_out_limit)")
        if self.trees_filtered:
            out.append(f"trees filtered   {self.trees_filtered} (below minimum layers/width)")
        if self.hubs:
            busiest = ", ".join(f"{number} ({count})" for number, count in self.hubs)
            out.append(f"busiest numbers  {busiest}")
        return out


def _hms(seconds: float) -> str:
    seconds = float(seconds)
    sign = "-" if seconds < 0 else ""
    seconds = abs(seconds)
    if seconds < 60:
        return f"{sign}{seconds:.0f}s"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{sign}{minutes:.0f}m {rest:.0f}s"
    hours, minutes = divmod(minutes, 60)
    return f"{sign}{hours:.0f}h {minutes:.0f}m"


def measure(result: BuildResult, top_hubs: int = 5) -> ForestMetrics:
    nodes = list(result.walk())
    metrics = ForestMetrics(
        calls=len(nodes),
        trees=result.tree_count(),
        roots=result.root_count(),
        seeds=len(result.forests),
        depth=result.depth(),
        truncated_nodes=result.truncated_nodes,
        trees_filtered=result.trees_filtered,
        cross_links=result.cross_links,
        roots_merged=result.roots_merged,
        repeated_calls=sum(1 for node in nodes if node.repeat_count > 1),
    )
    if not nodes:
        return metrics

    numbers = set()
    per_layer: Counter[int] = Counter()
    for node in nodes:
        numbers.add(node.call.caller)
        numbers.add(node.call.receiver)
        per_layer[node.layer] += 1

    durations = [node.call.duration for node in nodes]
    metrics.unique_numbers = len(numbers)
    metrics.per_layer = dict(per_layer)
    metrics.span_seconds = max(n.call.end for n in nodes) - min(n.call.start for n in nodes)
    metrics.total_talk_seconds = sum(durations)
    metrics.median_call_seconds = statistics.median(durations)

    delays = propagation_delays(result)
    if delays:
        metrics.median_delay_seconds = statistics.median(delays)
        metrics.max_delay_seconds = max(delays)
        metrics.overlapping_links = sum(1 for d in delays if d < 0)

    metrics.hubs = hub_numbers(result, top_hubs)
    return metrics
