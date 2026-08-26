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
    # A call appears on exactly one row. repeat_* says where it falls among
    # the calls between the same pair in the same tree; also_links_to names
    # the other parents it links to, which no single row could carry.
    "repeat_index", "repeat_count", "also_links_to",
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
            for root in tree.roots:
                _emit_rows(writer, forest.seed, tree_index, root, parent=None)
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
        "repeat_index": node.repeat_index,
        "repeat_count": node.repeat_count,
        "also_links_to": ";".join(node.also_links_to),
    })
    for child in node.children:
        _emit_rows(writer, seed, tree_index, child, node)


def render_dot(result: BuildResult) -> str:
    """Graphviz DOT, for anyone who wants to lay the forest out properly.

    Nodes are calls, not numbers: the same pair may speak more than once and
    those are distinct events.

    Each tree becomes a cluster, so a merged tree is visibly one thing. A call
    reached from more than one parent has one node and several incoming edges;
    the ones outside the spanning tree are dashed and do not pull on the
    layout, which is what keeps a graph readable as a tree.
    """
    lines = [
        "digraph call_trees {",
        "  rankdir=" + ("BT" if result.params.is_tree_up else "TB") + ";",
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10];',
        '  edge [color="#898781"];',
    ]
    shades = ["#104281", "#1c5cab", "#2a78d6", "#5598e7", "#86b6ef"]
    cluster = 0

    for forest in result.forests:
        for index, tree in enumerate(forest.trees, 1):
            lines.append(f"  subgraph cluster_{cluster} {{")
            cluster += 1
            lines.append('    style="rounded"; color="#c3c2b7"; fontname="Helvetica";')
            lines.append(f'    fontsize=10; labeljust="l"; label="{_escape(forest.seed)}'
                         f' · tree {index} · {len(tree.roots)} root call(s)";')
            for node in tree.walk():
                fill = shades[min(node.layer, len(shades) - 1)]
                font = "#ffffff" if node.layer <= 2 else "#0b0b0b"
                caller = _with_identification(node.call.caller, node.call.caller_name)
                receiver = _with_identification(node.call.receiver, node.call.receiver_name)
                repeat = (f"  ×{node.repeat_index}/{node.repeat_count}"
                          if node.repeat_count > 1 else "")
                label = (f"{caller}\\n{receiver}\\n"
                         f"{iso(node.call.start)[11:19]} · "
                         f"{node.call.duration:.0f}s{repeat}")
                lines.append(
                    f'    "{node.call.call_id}" [label="{label}", '
                    f'fillcolor="{fill}", fontcolor="{font}"];'
                )
                for child in node.children:
                    lines.append(
                        f'    "{node.call.call_id}" -> "{child.call.call_id}";'
                    )
                for target in node.also_links_to:
                    lines.append(
                        f'    "{node.call.call_id}" -> "{target}" '
                        f'[style=dashed, constraint=false];'
                    )
            lines.append("  }")

    lines.append("}")
    return "\n".join(lines)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _with_identification(number: str, identification: str) -> str:
    """`Identification (number)` for a DOT label, escaped, when there is one.

    Same order as every other view: what the party is called, then its number.
    """
    if not identification:
        return number
    return f"{_escape(identification)} ({number})"
