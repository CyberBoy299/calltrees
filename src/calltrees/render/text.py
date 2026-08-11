"""Terminal rendering.

Defaults to pure ASCII, because Windows consoles and CI logs still mangle box
drawing often enough that a readable fallback is worth having.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..engine.builder import BuildResult, Forest
from ..engine.domain import Call, Tree, TreeNode
from ..engine.metrics import ForestMetrics, measure

__all__ = ["render_text", "render_tree", "render_metrics"]

_GLYPHS = {
    "ascii": {"tee": "|-- ", "elbow": "`-- ", "pipe": "|   ", "gap": "    ", "arrow": "->"},
    "unicode": {"tee": "├── ", "elbow": "└── ", "pipe": "│   ", "gap": "    ", "arrow": "→"},
}


def _clock(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%H:%M:%S")


def _party(number: str, identification: str) -> str:
    """`Identification (number)` when there is one, else just the number.

    The identification leads for the same reason it does in the HTML views: it
    is what a reader recognises, and the number is what they check afterwards.
    Kept conditional so records carrying no identification render exactly as
    they did before the field existed.
    """
    return f"{identification} ({number})" if identification else number


def _label(call: Call, arrow: str) -> str:
    caller = _party(call.caller, call.caller_name)
    receiver = _party(call.receiver, call.receiver_name)
    return (
        f"{caller} {arrow} {receiver}"
        f"  [{_clock(call.start)}-{_clock(call.end)}, {call.duration:.0f}s]"
        f"  #{call.call_id}"
    )


def _notes(node: TreeNode) -> str:
    """The `x of n` marker for a pair that spoke more than once in this tree."""
    if node.repeat_count > 1:
        return f"  [repeat {node.repeat_index}/{node.repeat_count}]"
    return ""


def render_tree(
    node: TreeNode,
    prefix: str = "",
    is_last: bool = True,
    is_root: bool = True,
    style: str = "ascii",
) -> list[str]:
    glyphs = _GLYPHS[style]
    label = _label(node.call, glyphs["arrow"]) + _notes(node)
    if is_root:
        lines = [label]
        child_prefix = ""
    else:
        branch = glyphs["elbow"] if is_last else glyphs["tee"]
        lines = [prefix + branch + label]
        child_prefix = prefix + (glyphs["gap"] if is_last else glyphs["pipe"])

    if node.truncated:
        lines.append(child_prefix + "... truncated (fan_out_limit reached)")

    # The indented form can only show a call once, so a call this one also
    # links to -- already in the tree under another parent -- is named here
    # rather than repeated. The graph view draws both links properly.
    if node.also_links_to:
        also = ", ".join("#" + call_id for call_id in node.also_links_to)
        lines.append(child_prefix + f"... also links to {also} (already in this tree)")

    for index, child in enumerate(node.children):
        lines += render_tree(
            child, child_prefix, index == len(node.children) - 1, False, style
        )
    return lines


def _render_tree(tree: Tree, index: int, style: str) -> str:
    """One tree: a caption, then each of its root calls with what grew from it."""
    roots = len(tree.roots)
    caption = (
        f"--- tree {index}: {tree.size()} call(s), {roots} root call(s), "
        f"{tree.depth()} tier(s), width {tree.width()}"
    )
    if tree.cross_links():
        caption += f", {tree.cross_links()} cross link(s)"
    blocks = ["\n".join(render_tree(root, style=style)) for root in tree.roots]
    return caption + "\n" + "\n".join(blocks)


def _render_forest(forest: Forest, direction: str, style: str) -> str:
    header = f"=== {forest.seed}  [{direction}]  {len(forest.trees)} tree(s) ==="
    if not forest.trees:
        return header + "\n  (no calls in this time range)"
    body = "\n\n".join(
        _render_tree(tree, index, style)
        for index, tree in enumerate(forest.trees, 1)
    )
    return f"{header}\n{body}\n  -- {forest.size()} call(s), depth {forest.depth()}"


def render_metrics(metrics: ForestMetrics) -> str:
    return "--- summary ---\n" + "\n".join("  " + line for line in metrics.lines())


def render_text(
    result: BuildResult,
    style: str = "ascii",
    with_metrics: bool = True,
) -> str:
    if style not in _GLYPHS:
        raise ValueError(f"unknown style {style!r}; use 'ascii' or 'unicode'")

    direction = "many -> one (up)" if result.params.is_tree_up else "one -> many (down)"
    if style == "unicode":
        direction = direction.replace("->", "→")

    blocks = [_render_forest(f, direction, style) for f in result.forests]
    if with_metrics and result.size():
        blocks.append(render_metrics(measure(result)))
    return "\n\n".join(blocks)
