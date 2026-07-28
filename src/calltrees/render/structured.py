"""Machine-readable output: JSON, CSV, and Graphviz DOT.

CSV is flattened one row per call with a parent pointer, which is what
spreadsheet and SQL users actually want -- nested JSON is awkward to pivot.
"""

from __future__ import annotations

import csv
import io
import json

from ..engine.builder import BuildResult
from ..engine.domain import TreeNode, iso
from ..engine.metrics import measure

__all__ = ["render_json", "render_csv", "render_dot"]

CSV_COLUMNS = [
    "seed", "tree_index", "layer", "call_id", "parent_call_id",
    "caller", "caller_name", "receiver", "receiver_name",
    "start_iso", "end_iso", "duration_sec", "truncated",
]


def render_json(result: BuildResult, indent: int | None = 2,
                with_metrics: bool = True) -> str:
    payload = result.as_dict()
    if with_metrics:
        payload["metrics"] = measure(result).as_dict()
    return json.dumps(payload, indent=indent, ensure_ascii=False)


def render_csv(result: BuildResult) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()

    for forest in result.forests:
        for tree_index, tree in enumerate(forest.trees):
            _emit_rows(writer, forest.seed, tree_index, tree, parent=None)
    return buffer.getvalue()


def _emit_rows(writer, seed: str, tree_index: int, node: TreeNode,
               parent: TreeNode | None) -> None:
    writer.writerow({
        "seed": seed,
        "tree_index": tree_index,
        "layer": node.layer,
        "call_id": node.call.call_id,
        "parent_call_id": parent.call.call_id if parent else "",
        "caller": node.call.caller,
        "caller_name": node.call.caller_name,
        "receiver": node.call.receiver,
        "receiver_name": node.call.receiver_name,
        "start_iso": iso(node.call.start),
        "end_iso": iso(node.call.end),
        "duration_sec": round(node.call.duration, 3),
        "truncated": "yes" if node.truncated else "",
    })
    for child in node.children:
        _emit_rows(writer, seed, tree_index, child, node)


def render_dot(result: BuildResult) -> str:
    """Graphviz DOT, for anyone who wants to lay the forest out properly.

    Nodes are calls, not numbers: the same pair may speak more than once and
    those are distinct events.
    """
    lines = [
        "digraph call_trees {",
        "  rankdir=" + ("BT" if result.params.is_tree_up else "TB") + ";",
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10];',
        '  edge [color="#898781"];',
    ]
    shades = ["#104281", "#1c5cab", "#2a78d6", "#5598e7", "#86b6ef"]

    for forest in result.forests:
        for node in forest.walk():
            fill = shades[min(node.layer, len(shades) - 1)]
            font = "#ffffff" if node.layer <= 2 else "#0b0b0b"
            caller = _with_name(node.call.caller, node.call.caller_name)
            receiver = _with_name(node.call.receiver, node.call.receiver_name)
            label = (f"{caller}\\n{receiver}\\n"
                     f"{iso(node.call.start)[11:19]} · {node.call.duration:.0f}s")
            lines.append(
                f'  "{node.call.call_id}" [label="{label}", '
                f'fillcolor="{fill}", fontcolor="{font}"];'
            )
            for child in node.children:
                lines.append(f'  "{node.call.call_id}" -> "{child.call.call_id}";')

    lines.append("}")
    return "\n".join(lines)


def _with_name(number: str, name: str) -> str:
    """`number (Name)` for a DOT label, escaped, when a name is present."""
    if not name:
        return number
    safe = name.replace("\\", "\\\\").replace('"', '\\"')
    return f"{number} ({safe})"
