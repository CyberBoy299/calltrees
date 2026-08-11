/* Call-tree viewer: owns its styles and builds its whole UI into a container.
 *
 * Single source of truth for rendering. visualize.py inlines this file into the
 * standalone HTML output; sandbox.html loads it with a plain <script src>.
 *
 *   renderViewer(data, rootElement, lang)
 *
 * lang is "en" or "he" and defaults to English. Its two consequences are the
 * STRINGS table below and RTL: the stylesheet is written in logical properties
 * so text and boxes mirror themselves, while the two views drawn from
 * coordinates -- the graph and the timeline -- are mirrored explicitly, because
 * `dir` cannot reach an x in an SVG or a percentage in a style attribute.
 * The page's own <html dir> is set by render/html.py from the same language.
 *
 * data = { meta: {...}, forests: [ { seed, trees: [tree] } ] }
 * tree = { roots: [node], root_count, calls, layers, width, cross_links }
 * node = { call_id, caller, receiver, caller_name, receiver_name,
 *          start, end, duration_sec, layer, children,
 *          also_links_to, repeat_index, repeat_count }
 * caller_name/receiver_name carry the party's IDENTIFICATION -- free text the
 * source may put anything in: a person, a role, an employer, an area, or
 * several of those at once. (The wire keeps the older `_name` spelling; the
 * views do not, because "name" promises one thing and the field holds many.)
 * "" when the source supplied none. start/end are epoch seconds.
 *
 * Every view leads with the identification and trails the number, because the
 * identification is what a reader recognises and the number is what they check
 * afterwards. Where a party has no identification the number leads instead,
 * in the same primary style -- a row must not look like it lost a line.
 *
 * A tree may hold SEVERAL roots: root calls within the linking window of one
 * another are one episode. Within a seed a call appears exactly once, so
 * `children` is a spanning tree and `also_links_to` names the calls a node
 * also links to that are already in the tree. The graph view draws calls as
 * edges between numbers, so it shows those links as they really are; the
 * indented views can only place a call once and note the rest.
 */
(function () {
  "use strict";

  var CSS = `
  .viz-root *, .viz-root *::before, .viz-root *::after { box-sizing: border-box; }
  .viz-root {
    color-scheme: light;
    --surface-1:#fcfcfb; --plane:#f9f9f7;
    --text-primary:#0b0b0b; --text-secondary:#52514e; --muted:#898781;
    --grid:#e1e0d9; --baseline:#c3c2b7; --border:rgba(11,11,11,0.10);
    --hit:rgba(42,120,214,0.12);
    /* ordinal depth ramp, one hue, validated: monotone L, dL>=0.06, 2.06:1 light end */
    --L0:#104281; --L1:#1c5cab; --L2:#2a78d6; --L3:#5598e7; --L4:#86b6ef;
    font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
    color:var(--text-primary);
  }
  @media (prefers-color-scheme: dark) {
    :root:where(:not([data-theme="light"])) .viz-root {
      color-scheme: dark;
      --surface-1:#1a1a19; --plane:#0d0d0d;
      --text-primary:#ffffff; --text-secondary:#c3c2b7; --muted:#898781;
      --grid:#2c2c2a; --baseline:#383835; --border:rgba(255,255,255,0.10);
      --hit:rgba(57,135,229,0.20);
      --L0:#b7d3f6; --L1:#86b6ef; --L2:#5598e7; --L3:#2a78d6; --L4:#1c5cab;
    }
  }
  :root[data-theme="dark"] .viz-root {
    color-scheme: dark;
    --surface-1:#1a1a19; --plane:#0d0d0d;
    --text-primary:#ffffff; --text-secondary:#c3c2b7; --muted:#898781;
    --grid:#2c2c2a; --baseline:#383835; --border:rgba(255,255,255,0.10);
    --hit:rgba(57,135,229,0.20);
    --L0:#b7d3f6; --L1:#86b6ef; --L2:#5598e7; --L3:#2a78d6; --L4:#1c5cab;
  }

  .viz-root .sub { color:var(--text-secondary); font-size:13px; margin-bottom:14px; }
  .viz-root .chips { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:14px; }
  .viz-root .chip { font-size:12px; color:var(--text-secondary); background:var(--surface-1);
    border:1px solid var(--border); border-radius:999px; padding:3px 10px; }
  .viz-root .chip b { color:var(--text-primary); font-weight:600; }

  .viz-root .stats { display:flex; flex-wrap:wrap; gap:10px; margin-bottom:16px; }
  .viz-root .stat { background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; padding:9px 14px; min-width:96px; }
  .viz-root .stat .v { font-size:21px; font-weight:600; letter-spacing:-0.02em; }
  .viz-root .stat .k { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.05em; }

  /* The toolbar follows you down a long forest: sticky to the top of whatever
   * is scrolling (the page standalone, the iframe in the web UI). Opaque and
   * gutter-bleeding so rows pass underneath rather than through it. */
  .viz-root .bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center;
    position:sticky; top:0; z-index:30; background:var(--plane);
    margin:0 -24px 12px; padding:10px 24px; border-bottom:1px solid var(--border); }
  .viz-root.big .bar { margin:0 -20px 12px; padding:10px 20px; }   /* matches the enlarged padding */
  .viz-root .tabs { display:flex; gap:2px; background:var(--surface-1);
    border:1px solid var(--border); border-radius:8px; padding:2px; }
  .viz-root .tabs button { font:inherit; font-size:13px; border:0; background:transparent;
    cursor:pointer; color:var(--text-secondary); padding:5px 13px; border-radius:6px; }
  .viz-root .tabs button[aria-selected="true"] { background:var(--plane); color:var(--text-primary); font-weight:600; }
  .viz-root input[type="search"] { font:inherit; font-size:13px; padding:6px 11px; min-width:225px;
    border:1px solid var(--border); border-radius:8px; background:var(--surface-1); color:var(--text-primary); }
  .viz-root .ghost { font:inherit; font-size:12px; cursor:pointer; padding:6px 11px;
    border:1px solid var(--border); border-radius:8px; background:var(--surface-1); color:var(--text-secondary); }
  .viz-root .ghost:hover { color:var(--text-primary); }
  /* icon-only button: same box as a text ghost, so the bar stays level */
  .viz-root .ghost.icon { display:inline-flex; align-items:center; justify-content:center;
    padding:8px 9px; }
  .viz-root .ghost.icon svg { display:block; }

  .viz-root .legend { display:flex; align-items:center; gap:14px; flex-wrap:wrap;
    margin-bottom:12px; font-size:12px; color:var(--text-secondary); }
  .viz-root .legend .items { display:flex; gap:12px; flex-wrap:wrap; }
  .viz-root .legend .item { display:flex; align-items:center; gap:5px; }

  .viz-root .sw { width:10px; height:10px; border-radius:3px; flex:none; display:inline-block; }
  .viz-root .lay-0{background:var(--L0)} .viz-root .lay-1{background:var(--L1)}
  .viz-root .lay-2{background:var(--L2)} .viz-root .lay-3{background:var(--L3)}
  .viz-root .lay-4{background:var(--L4)}

  .viz-root .panel { background:var(--surface-1); border:1px solid var(--border);
    border-radius:12px; padding:16px; overflow-x:auto; }

  /* Enlarged: whichever view is showing takes the screen. The overlay class is
   * the fallback for when the browser will not grant real fullscreen -- same
   * result, drawn ourselves. */
  .viz-root.overlay { position:fixed; inset:0; z-index:100; overflow:auto;
    background:var(--plane); padding:20px; }
  .viz-root.big .panel { min-height:calc(100vh - 240px); }
  .viz-root.big .tl, .viz-root.big table { font-size:14px; }
  .viz-root:fullscreen { background:var(--plane); padding:20px; overflow:auto; }
  .viz-root:-webkit-full-screen { background:var(--plane); padding:20px; overflow:auto; }
  .viz-root .seed-h { font-size:13px; font-weight:600; margin:0 0 2px; }
  .viz-root .seed-s { font-size:12px; color:var(--muted); margin-bottom:12px; }
  .viz-root .seed + .seed { margin-top:20px; padding-top:18px; border-top:1px solid var(--grid); }

  .viz-root .tree ul { list-style:none; margin:0; padding-inline-start:20px; }
  .viz-root .tree > ul { padding-inline-start:0; }
  .viz-root .tree li { position:relative; padding-inline-start:20px; }
  .viz-root .tree > ul > li { padding-inline-start:0; }
  .viz-root .tree ul ul li::before { content:""; position:absolute; inset-inline-start:0; top:0; bottom:0;
    border-inline-start:1px solid var(--grid); }
  .viz-root .tree ul ul li:last-child::before { bottom:auto; height:16px; }
  .viz-root .tree ul ul li::after { content:""; position:absolute; inset-inline-start:0; top:16px;
    width:13px; border-top:1px solid var(--grid); }
  .viz-root .tree li.collapsed > ul { display:none; }

  .viz-root .node { display:inline-flex; align-items:center; gap:8px; padding:4px 9px;
    margin:1px 0; border-radius:8px; border:1px solid transparent; }
  .viz-root .node:hover { background:var(--hit); }
  .viz-root .node.hit { background:var(--hit); border-color:var(--border); }
  .viz-root tr.hit, .viz-root .trow.hit { background:var(--hit); }
  .viz-root .dim { opacity:.32; }
  .viz-root .tw { font:inherit; font-size:10px; width:16px; height:16px; flex:none;
    border:1px solid var(--border); border-radius:4px; cursor:pointer;
    background:var(--plane); color:var(--text-secondary); line-height:1; padding:0; }
  .viz-root .tw.leaf { visibility:hidden; }
  /* -- the identity pair -------------------------------------------------
   * A party is written as two things: what it is called, and its number.
   * Whichever leads is .pid -- bold and full contrast; the other trails it as
   * .sid, quieter and a size down. The identification leads wherever the
   * source gave one; with none, the NUMBER takes .pid rather than being left
   * as a demoted .sid with nothing above it. */
  .viz-root .pid { font-weight:600; }
  .viz-root .sid { color:var(--text-secondary); font-weight:500; font-size:12px;
    margin-inline-start:6px; }
  .viz-root .num { font-variant-numeric:tabular-nums; }
  .viz-root td .sub { color:var(--muted); font-size:11px; font-weight:400; }
  .viz-root .arr { color:var(--muted); }
  .viz-root .meta { color:var(--text-secondary); font-size:12px; font-variant-numeric:tabular-nums; }
  .viz-root .cid { color:var(--muted); font-size:11px; }
  /* status amber + an explicit label: truncation must never be silent */
  .viz-root .trunc { font-size:10.5px; font-weight:600; color:#0b0b0b;
    background:#fab219; border-radius:999px; padding:1px 8px; white-space:nowrap; }

  .viz-root .tl { position:relative; }
  .viz-root .axis { position:relative; height:20px; margin-inline-start:var(--lw);
    border-bottom:1px solid var(--baseline); }
  .viz-root .tick { position:absolute; top:0; font-size:11px; color:var(--muted);
    transform:translateX(-50%); white-space:nowrap; font-variant-numeric:tabular-nums; }
  .viz-root .rows { position:relative; padding-top:6px; }
  .viz-root .gridlines { position:absolute; inset-inline-start:var(--lw); inset-inline-end:0;
    top:0; bottom:0; pointer-events:none; }
  .viz-root .gl { position:absolute; top:0; bottom:0; width:1px; background:var(--grid); }
  .viz-root .trow { display:flex; align-items:center; height:24px; position:relative; }
  .viz-root .trow:hover { background:var(--hit); }
  .viz-root .tlabel { width:var(--lw); flex:none; font-size:12px; white-space:nowrap;
    overflow:hidden; text-overflow:ellipsis; padding-inline-end:12px;
    color:var(--text-secondary); font-variant-numeric:tabular-nums; }
  .viz-root .track { position:relative; flex:1; height:100%; }
  .viz-root .tbar { position:absolute; top:6px; height:12px; border-radius:4px;
    min-width:4px; box-shadow:0 0 0 2px var(--surface-1); }

  .viz-root table { border-collapse:collapse; width:100%; font-size:12.5px; }
  .viz-root th, .viz-root td { text-align:start; padding:6px 10px;
    border-bottom:1px solid var(--grid); white-space:nowrap; }
  .viz-root th { color:var(--muted); font-weight:600; font-size:11px;
    text-transform:uppercase; letter-spacing:.04em; }
  .viz-root td.n { font-variant-numeric:tabular-nums; }
  .viz-root .empty { color:var(--muted); font-size:13px; padding:10px 0; }

  .viz-tip { position:fixed; z-index:50; pointer-events:none; opacity:0; transition:opacity .1s;
    background:#fcfcfb; color:#0b0b0b; border:1px solid rgba(11,11,11,.10); border-radius:8px;
    padding:8px 11px; font:12px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
    box-shadow:0 6px 24px rgba(0,0,0,.16); max-width:280px; }
  @media (prefers-color-scheme: dark) {
    :root:where(:not([data-theme="light"])) .viz-tip {
      background:#1a1a19; color:#fff; border-color:rgba(255,255,255,.10); }
  }
  :root[data-theme="dark"] .viz-tip { background:#1a1a19; color:#fff; border-color:rgba(255,255,255,.10); }
  /* The tip is where a shortened identification is recovered in full, so its value
   * column has to be able to wrap and its label column must not be squeezed
   * away by a long one. */
  .viz-tip .r { display:flex; justify-content:space-between; gap:14px;
    align-items:baseline; }
  .viz-tip .r span:first-child { opacity:.6; flex:none; }
  .viz-tip .r span:last-child { font-variant-numeric:tabular-nums;
    text-align:end; min-width:0; overflow-wrap:anywhere; }
  .viz-tip b { display:block; margin-bottom:4px; font-variant-numeric:tabular-nums; }

  /* -- width profile: calls per layer, the shape of the forest at a glance -- */
  .viz-root .profile { display:flex; align-items:flex-end; gap:3px; margin-bottom:16px;
    padding:10px 12px; background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; overflow-x:auto; }
  .viz-root .pcol { display:flex; flex-direction:column; align-items:center; gap:4px; min-width:34px; }
  .viz-root .pbar { width:100%; border-radius:3px 3px 0 0; min-height:2px; }
  .viz-root .pn { font-size:11px; font-variant-numeric:tabular-nums; color:var(--text-primary); font-weight:600; }
  .viz-root .pl { font-size:10px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .viz-root .ptitle { font-size:11px; color:var(--muted); text-transform:uppercase;
    letter-spacing:.05em; align-self:center; padding-inline-end:10px; margin-inline-end:4px;
    border-inline-end:1px solid var(--grid); white-space:nowrap; }

  /* -- propagation gap: the quantity the linking rule is actually about -- */
  .viz-root .gap { font-size:11px; color:var(--muted); font-variant-numeric:tabular-nums;
    white-space:nowrap; }
  .viz-root .gap.ov { color:#0b0b0b; background:#cfe6c8; border-radius:999px; padding:0 7px; font-weight:600; }
  @media (prefers-color-scheme: dark) {
    :root:where(:not([data-theme="light"])) .viz-root .gap.ov { color:#0b0b0b; background:#a8d39a; }
  }
  :root[data-theme="dark"] .viz-root .gap.ov { color:#0b0b0b; background:#a8d39a; }
  .viz-root .kids { font-size:10.5px; color:var(--text-secondary); background:var(--plane);
    border:1px solid var(--border); border-radius:999px; padding:0 7px;
    font-variant-numeric:tabular-nums; white-space:nowrap; }

  /* -- saying "again", without showing anything twice -------------------
   * .rep marks one call in a run between the same pair; .xlink names a call
   * that is in this tree already. Both are quieter than .trunc on purpose:
   * they report structure, not a limit that lost you data. */
  .viz-root .rep { font-size:10.5px; font-weight:600; color:var(--text-secondary);
    background:var(--plane); border:1px solid var(--baseline); border-radius:999px;
    padding:0 7px; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .viz-root .xlink { display:flex; align-items:center; gap:4px; flex-wrap:wrap;
    font-size:11.5px; color:var(--muted); padding:2px 8px;
    padding-inline-start:22px; }
  .viz-root .xchip { font:inherit; font-weight:600; color:var(--text-secondary);
    background:var(--plane); border:1px dashed var(--baseline); border-radius:999px;
    padding:0 8px; cursor:pointer; font-variant-numeric:tabular-nums; }
  .viz-root .xchip:hover { background:var(--hit); color:var(--text-primary); }

  /* -- experimental hop summaries: one sentence per layer, above the tree --
   * Marked as generated text rather than measured fact, because that is what
   * it is: the number beside it is the layer it describes, and the wording is
   * a model's reading of free-text identifications. Absent entirely when the
   * build did not ask for summaries, so nothing here reserves space. */
  .viz-root .sums { background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; padding:10px 14px; margin:10px 0 14px; }
  .viz-root .sums-h { font-size:11px; color:var(--muted); text-transform:uppercase;
    letter-spacing:.05em; margin-bottom:6px; display:flex; align-items:center; gap:8px; }
  .viz-root .sums-h .tagx { text-transform:none; letter-spacing:0; font-weight:600;
    color:#0b0b0b; background:#fab219; border-radius:999px; padding:0 7px; font-size:10px; }
  .viz-root .sumtree { font-size:10px; color:var(--muted); text-transform:uppercase;
    letter-spacing:.04em; margin:8px 0 2px; padding-bottom:3px;
    border-bottom:1px solid var(--grid); }
  .viz-root .sumtree:first-of-type { margin-top:2px; }
  .viz-root .sumrow { display:flex; gap:9px; align-items:baseline; padding:2px 0;
    font-size:13px; color:var(--text-primary); }
  .viz-root .sumrow .lay { flex:none; font-size:10px; font-weight:600; min-width:22px;
    text-align:center; border-radius:4px; padding:1px 0; color:#fff;
    font-variant-numeric:tabular-nums; }
  :root[data-theme="light"] .viz-root .sumrow .lay, .viz-root .sumrow .lay { color:#fff; }

  /* -- one tree's caption, above its roots -- */
  .viz-root .tcap { font-size:11px; color:var(--muted); margin:12px 0 2px;
    padding-bottom:4px; border-bottom:1px solid var(--grid);
    text-transform:uppercase; letter-spacing:.04em; }
  .viz-root .tcap b { color:var(--text-secondary); }

  /* -- tree score: the badge, and the rail that carries its colour --
     The badge is the number; the rail is what makes a column of trees
     readable as a ranking without reading any of the numbers. Both take
     their colour inline from scoreColor(), because the scale is continuous
     and a class per bucket would quantise it. */
  .viz-root .tscore { display:inline-block; margin-inline-start:8px;
    padding:1px 7px; border-radius:9px; font-weight:600; font-size:10px;
    letter-spacing:.02em; font-variant-numeric:tabular-nums;
    vertical-align:1px; }
  .viz-root .tcap { border-inline-start:6px solid transparent;
    padding-inline-start:10px; }
  /* An unscored tree gets the muted rail, never the cold end of the scale:
     "nobody judged this" and "judged, and dull" must not look alike. */
  .viz-root .tcap.unscored { border-inline-start-color:var(--grid); }
  .viz-root .tscore.unscored { background:transparent; color:var(--muted);
    border:1px solid var(--grid); font-weight:500; }
  .viz-root .tcov { color:var(--muted); font-weight:400; }
  /* The tree's own score, stated once and loudly at the head of the tree --
     the badge on the caption line is a label, this is the headline. */
  .viz-root .tscore.big { font-size:13px; padding:3px 11px; border-radius:11px;
    letter-spacing:.01em; }

  /* -- one call, painted by its score --
     A rail down the leading edge of every row plus a wash behind it, so a
     block of hot calls is legible as a block rather than as a column of
     numbers to be read one at a time. --sc is the solid colour, --sct the
     same colour at low alpha; both are set per row from scoreColor(). */
  .viz-root .srail { width:5px; align-self:stretch; border-radius:3px; flex:none;
    margin-inline-end:7px; background:var(--sc, var(--grid)); }
  .viz-root .srail.unscored { background:repeating-linear-gradient(
    45deg, var(--grid), var(--grid) 2px, transparent 2px, transparent 4px); }
  .viz-root .node.scored { background:linear-gradient(to right,
    var(--sct), transparent 62%); }
  .viz-root[dir="rtl"] .node.scored { background:linear-gradient(to left,
    var(--sct), transparent 62%); }
  .viz-root .trow.scored { background:linear-gradient(to right,
    var(--sct), transparent 40%); }
  .viz-root[dir="rtl"] .trow.scored { background:linear-gradient(to left,
    var(--sct), transparent 40%); }

  /* -- the legend, once per page: what the colours mean -- */
  .viz-root .slegend { display:flex; align-items:center; gap:8px;
    flex-wrap:wrap; font-size:11px; color:var(--muted); margin:2px 0 10px; }
  .viz-root .sramp { width:132px; height:8px; border-radius:4px; }
  .viz-root .slegend .lend { font-variant-numeric:tabular-nums; }
  .viz-root .snote { color:var(--muted); font-size:11px; margin:0 0 8px; }

  /* -- lineage: the chain from a call back to the seed -- */
  .viz-root .node.anc, .viz-root .trow.anc, .viz-root tr.anc { background:var(--hit); }
  /* box-shadow has no logical form, so the selected row's edge marker is the
     one rule that needs an explicit RTL spelling. */
  .viz-root .node.sel, .viz-root .trow.sel, .viz-root tr.sel {
    background:var(--hit); box-shadow:inset 2px 0 0 var(--text-primary); }
  .viz-root[dir="rtl"] .node.sel, .viz-root[dir="rtl"] .trow.sel,
  .viz-root[dir="rtl"] tr.sel { box-shadow:inset -2px 0 0 var(--text-primary); }
  /* The strip is a FIXED height, and clips. Nothing it can be asked to show
   * changes its size: not the bold hop labels, not a chain long enough to
   * wrap, not the Clear button arriving. 52px is the Clear button (the tallest
   * thing in there, always in the DOM and merely invisible when idle) plus the
   * padding and border, with a couple of pixels of slack for font metrics.
   *
   * This matters more than it sounds. Anything that resizes here moves every
   * view below it, and it resizes at exactly the moment you have clicked
   * something -- so the thing you aimed at slides out from under the pointer. */
  .viz-root .lineage { font-size:12px; color:var(--text-secondary); margin-bottom:12px;
    padding:8px 12px; background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; display:flex; align-items:center; gap:8px;
    height:52px; overflow:hidden; }
  .viz-root .lineage.idle { color:var(--muted); }
  .viz-root .lineage .lbody { flex:1 1 auto; min-width:0; display:flex; align-items:center;
    gap:8px; white-space:nowrap; overflow-x:auto; overflow-y:hidden;
    scrollbar-width:none; -ms-overflow-style:none; }
  /* A scrollbar in a 32px strip would eat the line it is scrolling. */
  .viz-root .lineage .lbody::-webkit-scrollbar { display:none; }
  .viz-root .lineage .x-clear { flex:none; }
  .viz-root .lineage.idle .x-clear { visibility:hidden; }
  .viz-root .lineage b { color:var(--text-primary); font-variant-numeric:tabular-nums; }
  .viz-root .lineage .hop { display:inline-flex; align-items:center; gap:5px; }
  .viz-root .lineage .sep { color:var(--muted); }

  /* -- node-link graph -- */
  /* The graph behaves like a workspace -- numbers move, the background pans
   * and clears the selection -- but looks like the rest of the panel. Nothing
   * is drawn to announce that: a texture behind a diagram competes with it. */
  .viz-root .gcanvas { position:relative; overflow:auto; overscroll-behavior:contain;
    max-height:min(68vh, 760px); cursor:grab; touch-action:none; }
  /* Belt and braces against a pan turning into a text selection: the press is
   * cancelled in JS, and while the pan runs nothing in here is selectable at
   * all. Only while it runs -- a number in the graph stays copyable when you
   * are not dragging. */
  .viz-root .gcanvas.panning { cursor:grabbing;
    -webkit-user-select:none; user-select:none; }
  .viz-root .big .gcanvas { max-height:calc(100vh - 260px); }

  .viz-root .graph { display:block; overflow:visible; }
  /* one edge per call: a thin line + arrowhead, with a fat invisible hit path
   * so the thin stroke is still easy to hover/click */
  .viz-root .graph .gedge { cursor:pointer; }
  .viz-root .graph .ehit { fill:none; stroke:transparent; stroke-width:12px; }
  .viz-root .graph .edge { fill:none; stroke:var(--baseline); stroke-width:1.25px; }
  .viz-root .graph .ehead { fill:var(--baseline); stroke:none; }
  /* -- routes painted by the score of the call they are --
     An edge IS a call, so this is the score arriving on the thing it was
     measured from. Drawn heavier as well as coloured: on a dark canvas a hue
     change alone reads as a rendering artefact, while a thick hot line reads
     as a route. --ec is set per edge from scoreColor(); these rules sit BEFORE
     the .anc/.sel ones on purpose, so selecting a call still overrides its
     score colour -- what you clicked has to stay the loudest thing on screen. */
  .viz-root .graph .gedge.scored .edge { stroke:var(--ec); stroke-width:3px; }
  .viz-root .graph .gedge.scored .ehead { fill:var(--ec); }
  .viz-root .graph .gedge.unscored .edge { stroke-dasharray:4 4; opacity:.75; }
  .viz-root .graph .gedge.anc .edge, .viz-root .graph .gedge.hit .edge {
    stroke:var(--text-primary); stroke-width:2px; }
  .viz-root .graph .gedge.anc .ehead, .viz-root .graph .gedge.hit .ehead { fill:var(--text-primary); }
  .viz-root .graph .gedge.sel .edge { stroke:var(--text-primary); stroke-width:2.5px; }
  .viz-root .graph .gedge.sel .ehead { fill:var(--text-primary); }
  .viz-root .graph .gedge.dim { opacity:.3; }
  /* a bundled edge (several calls between the same pair) draws heavier, and its
   * x N badge carries a halo so it stays legible over the line */
  .viz-root .graph .gedge.multi .edge { stroke-width:2px; }
  .viz-root .graph .ecount { font-size:10px; font-weight:700; fill:var(--text-secondary);
    paint-order:stroke; stroke:var(--surface-1); stroke-width:3px; }
  .viz-root .graph .gedge.anc .ecount, .viz-root .graph .gedge.sel .ecount { fill:var(--text-primary); }
  /* one node per number/person */
  /* Numbers are grabbable: the layered grid is a starting point, and a hub
   * only becomes readable once you pull it clear of its neighbours.
   * touch-action:none hands the gesture to the pointer handler rather than to
   * the scroller, so a drag on a touchscreen moves the node. */
  .viz-root .graph .gnode { cursor:grab; touch-action:none;
    -webkit-user-select:none; user-select:none; }
  .viz-root .graph .gnode.dragging { cursor:grabbing; }
  .viz-root .graph .gnode.dragging .gbox { stroke:var(--text-primary); stroke-width:2px; }
  .viz-root .graph .gbox { rx:7; ry:7; fill:var(--surface-1); stroke:var(--border); stroke-width:1px; }
  .viz-root .graph .gnode.anc .gbox { stroke:var(--text-primary); stroke-width:1.5px; }
  .viz-root .graph .gnode.sel .gbox { stroke:var(--text-primary); stroke-width:2.5px; }
  .viz-root .graph .gnode.dim { opacity:.3; }
  .viz-root .graph .gdot { r:4.5; }
  /* the same pair, in the graph: .glabel leads, .gsub trails. Either can hold
     the number, so both carry tabular figures. */
  .viz-root .graph .glabel { font-size:11.5px; fill:var(--text-primary); font-weight:600;
    font-variant-numeric:tabular-nums; }
  .viz-root .graph .gsub { font-size:10px; fill:var(--muted);
    font-variant-numeric:tabular-nums; }
  .viz-root .graph .gnode.hit .gbox { stroke:var(--text-primary); stroke-width:1.5px; }
  /* separates one tree's subgraph from the next -- trees never fuse */
  .viz-root .graph .gdivide { stroke:var(--grid); stroke-width:1px; stroke-dasharray:3 5; }
  /* per-tree caption: how long that tree lasted */
  .viz-root .graph .gcap { font-size:11px; font-weight:600; fill:var(--text-secondary);
    font-variant-numeric:tabular-nums; }
  /* SVG paints with fill, not background -- the ramp needs both spellings */
  .viz-root .graph .lay-0{fill:var(--L0)} .viz-root .graph .lay-1{fill:var(--L1)}
  .viz-root .graph .lay-2{fill:var(--L2)} .viz-root .graph .lay-3{fill:var(--L3)}
  .viz-root .graph .lay-4{fill:var(--L4)}
  `;

  var MAXL = 4; // ramp has 5 steps; deeper layers clamp to the last

  /* -- the words --------------------------------------------------------
   *
   * One flat table per language, keyed by dotted names, with {placeholders}
   * for anything computed. Counts that need a singular go through plural(),
   * which picks between "<key>.one" and "<key>.other" -- Hebrew needs it in
   * the same places English does, so one rule covers both.
   *
   * `dir` is a property of the language here, not a separate option: nothing
   * can select Hebrew and get an LTR page. `arrow` is part of the same fact --
   * in an RTL line the caller sits on the RIGHT, so the arrow that means
   * "called" has to point the other way to still point at the receiver.
   *
   * Not translated, on purpose: phone numbers, call ids, timestamps, and the
   * parameter names echoed from the API (max_layers, fan_out_limit). They are
   * identifiers, and a translated identifier is a different identifier.
   */
  var STRINGS = {
    en: {
      "dir": "ltr",
      "arrow": "→",
      "unit.s": "s",
      "unit.m": "m",
      "unit.h": "h",
      "unit.d": "d",

      "sub.up": "Converging — many callers into one number, walking backwards in time.",
      "sub.down": "Diverging — one number outwards to many, walking forwards in time.",

      "chip.range": "range",
      "chip.window": "window",
      "chip.maxLayers": "max layers",
      "chip.minCall": "min call",
      "chip.minLayers": "min layers",
      "chip.minWidth": "min width",
      "chip.direction": "direction",
      "dir.oneToMany": "one → many",
      "dir.manyToOne": "many → one",

      "stat.calls": "calls",
      "stat.calls.t": "total calls across every tree in the result",
      "stat.trees": "trees",
      "stat.trees.t": "separate episodes found -- root calls within the window of each " +
        "other, or whose branches meet, count as one tree rather than several",
      "stat.depth": "depth",
      "stat.depth.t": "deepest tree, in tiers of calls (max_layers + 1)",
      "stat.numbers": "numbers",
      "stat.numbers.t": "distinct phone numbers taking part across the result",
      "stat.span": "span",
      "stat.span.t": "wall-clock time from the earliest call start to the latest call " +
        "end, across everything",
      "stat.width": "width",
      "stat.width.t": "widest tier of any single tree -- what minimal_tree_width filters on",
      "stat.truncated": "truncated",
      "stat.truncated.t": "nodes whose children were dropped by fan_out_limit",
      "stat.filtered": "filtered",
      "stat.filtered.t": "trees dropped for being below the minimum layers or width",
      "stat.merged": "merged",
      "stat.merged.t": "root calls folded into a tree already growing, rather than " +
        "starting one of their own",
      "stat.crossLinks": "cross links",
      "stat.crossLinks.t": "calls more than one parent links to. Each is kept once; the " +
        "extra links are drawn in the graph and noted in the tree",

      "profile.title": "calls per layer",
      "profile.col": "layer {layer}: {count} call(s)",
      "profile.layer": "L{layer}",

      "tab.graph": "Graph",
      "tab.tree": "Tree",
      "tab.timeline": "Timeline",
      "tab.table": "Table",

      "filter.placeholder": "Identification, number, call id…",
      "filter.aria": "Filter",
      "btn.expandAll": "Expand all",
      "btn.collapseAll": "Collapse all",
      "btn.reset": "Reset layout",
      "btn.reset.t": "Put every dragged number back where it was",
      "btn.enlarge": "Enlarge",
      "btn.enlarge.t": "Fill the screen with whichever view is showing",
      "btn.shrink": "Back to normal size",
      "btn.shrink.t": "Back to normal size (Esc)",

      "legend.layer": "Layer",
      "legend.root": "0 (root)",
      "legend.hint": "Click a number to trace it back to the seed in its tree; click a " +
        "call for every call between that pair. In the graph, drag a number to move it, " +
        "drag the background to pan, click it to clear.",

      "tip.caller": "caller",
      "tip.receiver": "receiver",
      "tip.start": "start",
      "tip.end": "end",
      "tip.duration": "duration",
      "tip.layer": "layer",
      "tip.callId": "call id",
      "tip.thisPair": "this pair",
      "tip.thisPair.v": "call {index} of {count} in this tree",
      "tip.alsoLinks": "also links to",
      "tip.truncated": "truncated",
      "tip.truncated.v": "fan-out limit reached",
      "tip.number": "number",
      "tip.placed": "calls placed",
      "tip.received": "calls received",
      "tip.inARow": "calls in a row",
      "tip.first": "first",
      "tip.last": "last",
      "tip.totalTalk": "total talk",
      "tip.gapToParent": "gap to parent",
      "tip.overlapValue": "{gap} overlap",

      "lin.track": "track",
      "lin.idle": "nothing selected — click a number, or a call",
      "lin.clear": "Clear",
      "lin.pair": "pair",
      "lin.pairSummary": "· {calls} call(s) between them across {trees} tree(s){when}",
      "lin.pairWhen": ", first {first} and last {last}",
      "lin.hops": "· {hops} hop(s) from the seed call, in this tree only",
      "lin.overlap": "overlap",

      "seed.summary": "{trees} tree(s) · {calls} call(s)",
      "seed.roots": " · {roots} root call(s)",

      "tcap.tree": "tree {index}",
      "th.score": "score",
      "score.t.call": "This call scored {score} of {max}.",
      "score.t.callUnscored": "The scoring service returned no score for this call.",
      "score.badge": "score {score}",
      "score.unscored": "unscored",
      "score.coverage": " (from {scored} of {total})",
      "score.t.scored": "Score {score} of {max}, taken as the {how} of the " +
        "{scored} scored call(s) in this tree, out of {total}.",
      "score.t.unscored": "The scoring service returned no score for any call " +
        "in this tree. Unscored is not a score of zero: it sorts after every " +
        "tree that has one.",
      "score.legend": "Trees ranked by score, highest first",
      "score.how.max": "highest",
      "score.how.mean": "mean",
      "score.how.sum": "sum",
      "score.partial": "{count} tree(s) came back unscored and sit at the end.",
      "score.failed": "Scoring did not complete: {reason}",
      "tcap.calls.one": "{count} call",
      "tcap.calls.other": "{count} calls",
      "tcap.roots": "{count} root calls, one episode",
      "tcap.tiers.one": "{count} tier",
      "tcap.tiers.other": "{count} tiers",
      "tcap.width": "width {count}",
      "tcap.crossLinks.one": "{count} cross link",
      "tcap.crossLinks.other": "{count} cross links",
      "tcap.t.many": "These {count} root calls sit within the linking window of one " +
        "another, or their branches meet, so they are one tree.",
      "tcap.t.one": "One root call and everything that linked to it.",

      "xlink.prefix": "↳ also links to ",
      "xlink.suffix": " — kept once, shown where it was reached first",
      "xlink.goto": "Go to this call. It is in this tree already, so it is kept once.",
      "xlink.here": "This call is in this tree already.",

      "row.gapOverlap.t": "overlapped its parent call by {gap}",
      "row.gapAfter.t": "followed its parent call after {gap}",
      "row.overlap": "overlap ",
      "row.kids": "{below} below · {deep} deep",
      "row.kids.t": "calls in this subtree, and how deep it runs",
      "row.rep.t": "these two numbers spoke {count} times in this tree; this is call " +
        "{index} of that run",
      "row.trunc": "truncated",
      "row.trunc.t": "children dropped by fan_out_limit",

      "empty.noCalls": "No calls in this time range.",

      "sum.title": "Layer summary",
      "sum.experimental": "experimental",
      "sum.note": "Written by a language model from the parties' identifications. Read it as a lead, not as evidence.",
      "sum.layer": "layer {layer}",


      "graph.aria": "{count} call tree(s) for seed {seed}",
      "graph.cap": "tree {index} · started {day} {time} · lasted {span} · {calls} call(s)",
      "graph.capRoots": " · {roots} root calls",
      "graph.cap.t": "This tree ran from {from} (earliest call start) to {to} (latest " +
        "call end). {calls} call(s) across {pairs} number pair(s).",
      "graph.cap.tRoots": " It began with {roots} root calls close enough in time to be " +
        "one episode.",

      "th.layer": "Layer",
      "th.caller": "Caller",
      "th.receiver": "Receiver",
      "th.start": "Start (UTC)",
      "th.end": "End",
      "th.duration": "Duration",
      "th.gap": "Gap",
      "th.gap.t": "gap to the parent call; negative means the calls overlapped",
      "th.repeat": "Repeat",
      "th.repeat.t": "where this call falls among the calls between the same pair in this tree",
      "th.callId": "Call id"
    },

    he: {
      "dir": "rtl",
      "arrow": "←",
      "unit.s": "שנ׳",
      "unit.m": "דק׳",
      "unit.h": "שע׳",
      "unit.d": "ימ׳",

      "sub.up": "מתכנס — מתקשרים רבים אל מספר אחד, בהליכה אחורה בזמן.",
      "sub.down": "מתפצל — מספר אחד החוצה אל רבים, בהליכה קדימה בזמן.",

      "chip.range": "טווח",
      "chip.window": "חלון",
      "chip.maxLayers": "מקסימום שכבות",
      "chip.minCall": "שיחה מזערית",
      "chip.minLayers": "מינימום שכבות",
      "chip.minWidth": "מינימום רוחב",
      "chip.direction": "כיוון",
      "dir.oneToMany": "אחד ← רבים",
      "dir.manyToOne": "רבים ← אחד",

      "stat.calls": "שיחות",
      "stat.calls.t": "סך השיחות בכל העצים בתוצאה",
      "stat.trees": "עצים",
      "stat.trees.t": "אירועים נפרדים שנמצאו — שיחות שורש שנמצאות בתוך חלון הקישור זו של " +
        "זו, או שענפיהן נפגשים, נחשבות לעץ אחד ולא לכמה",
      "stat.depth": "עומק",
      "stat.depth.t": "העץ העמוק ביותר, במפלסים של שיחות (max_layers + 1)",
      "stat.numbers": "מספרים",
      "stat.numbers.t": "מספרי טלפון ייחודיים המשתתפים בתוצאה",
      "stat.span": "טווח",
      "stat.span.t": "זמן השעון מתחילת השיחה המוקדמת ביותר ועד סוף המאוחרת ביותר, בכל התוצאה",
      "stat.width": "רוחב",
      "stat.width.t": "המפלס הרחב ביותר בעץ בודד כלשהו — מה ש‑minimal_tree_width מסנן לפיו",
      "stat.truncated": "נקטעו",
      "stat.truncated.t": "צמתים שילדיהם הושמטו בגלל fan_out_limit",
      "stat.filtered": "סוננו",
      "stat.filtered.t": "עצים שהושמטו משום שלא הגיעו למינימום השכבות או הרוחב",
      "stat.merged": "מוזגו",
      "stat.merged.t": "שיחות שורש שקופלו לתוך עץ שכבר צמח, במקום לפתוח עץ משלהן",
      "stat.crossLinks": "קישורים צולבים",
      "stat.crossLinks.t": "שיחות שיותר מהורה אחד מקושר אליהן. כל אחת נשמרת פעם אחת; " +
        "הקישורים הנוספים משורטטים בגרף ומצוינים בעץ",

      "profile.title": "שיחות לכל שכבה",
      "profile.col": "שכבה {layer}: {count} שיחות",
      "profile.layer": "ש{layer}",

      "tab.graph": "גרף",
      "tab.tree": "עץ",
      "tab.timeline": "ציר זמן",
      "tab.table": "טבלה",

      "filter.placeholder": "זיהוי, מספר, מזהה שיחה…",
      "filter.aria": "סינון",
      "btn.expandAll": "פתח הכול",
      "btn.collapseAll": "כווץ הכול",
      "btn.reset": "אפס פריסה",
      "btn.reset.t": "החזר כל מספר שנגרר למקומו המקורי",
      "btn.enlarge": "הגדלה",
      "btn.enlarge.t": "מלא את המסך בתצוגה המוצגת כעת",
      "btn.shrink": "חזרה לגודל רגיל",
      "btn.shrink.t": "חזרה לגודל רגיל (Esc)",

      "legend.layer": "שכבה",
      "legend.root": "0 (שורש)",
      "legend.hint": "לחץ על מספר כדי לעקוב אחריו בחזרה אל הזרע בתוך העץ שלו; לחץ על " +
        "שיחה כדי לראות את כל השיחות בין אותו זוג. בגרף, גרור מספר כדי להזיזו, גרור את " +
        "הרקע כדי להזיז את התצוגה, ולחץ עליו כדי לנקות.",

      "tip.caller": "מתקשר",
      "tip.receiver": "נמען",
      "tip.start": "התחלה",
      "tip.end": "סיום",
      "tip.duration": "משך",
      "tip.layer": "שכבה",
      "tip.callId": "מזהה שיחה",
      "tip.thisPair": "הזוג הזה",
      "tip.thisPair.v": "שיחה {index} מתוך {count} בעץ הזה",
      "tip.alsoLinks": "מקושר גם אל",
      "tip.truncated": "נקטע",
      "tip.truncated.v": "הושגה מגבלת ההתפצלות",
      "tip.number": "מספר",
      "tip.placed": "שיחות יוצאות",
      "tip.received": "שיחות נכנסות",
      "tip.inARow": "שיחות ברצף",
      "tip.first": "ראשונה",
      "tip.last": "אחרונה",
      "tip.totalTalk": "סך זמן שיחה",
      "tip.gapToParent": "פער מההורה",
      "tip.overlapValue": "חפיפה של {gap}",

      "lin.track": "מסלול",
      "lin.idle": "לא נבחר דבר — לחץ על מספר, או על שיחה",
      "lin.clear": "נקה",
      "lin.pair": "זוג",
      "lin.pairSummary": "· {calls} שיחות ביניהם על פני {trees} עצים{when}",
      "lin.pairWhen": ", הראשונה ב‑{first} והאחרונה ב‑{last}",
      "lin.hops": "· {hops} קפיצות משיחת הזרע, בעץ הזה בלבד",
      "lin.overlap": "חפיפה",

      "seed.summary": "{trees} עצים · {calls} שיחות",
      "seed.roots": " · {roots} שיחות שורש",

      "tcap.tree": "עץ {index}",
      "th.score": "ציון",
      "score.t.call": "השיחה הזו קיבלה ציון {score} מתוך {max}.",
      "score.t.callUnscored": "שירות הדירוג לא החזיר ציון לשיחה הזו.",
      "score.badge": "ציון {score}",
      "score.unscored": "ללא ציון",
      "score.coverage": " (מתוך {scored} מ־{total})",
      "score.t.scored": "ציון {score} מתוך {max}, שנלקח כ{how} של {scored} " +
        "השיחות המדורגות בעץ זה, מתוך {total}.",
      "score.t.unscored": "שירות הדירוג לא החזיר ציון לאף שיחה בעץ זה. היעדר " +
        "ציון אינו ציון אפס: עץ כזה ממוין אחרי כל עץ שיש לו ציון.",
      "score.legend": "העצים מדורגים לפי ציון, מהגבוה לנמוך",
      "score.how.max": "הגבוה ביותר",
      "score.how.mean": "הממוצע",
      "score.how.sum": "הסכום",
      "score.partial": "{count} עצים חזרו ללא ציון ומופיעים בסוף.",
      "score.failed": "הדירוג לא הושלם: {reason}",
      "tcap.calls.one": "שיחה אחת",
      "tcap.calls.other": "{count} שיחות",
      "tcap.roots": "{count} שיחות שורש, אירוע אחד",
      "tcap.tiers.one": "מפלס אחד",
      "tcap.tiers.other": "{count} מפלסים",
      "tcap.width": "רוחב {count}",
      "tcap.crossLinks.one": "קישור צולב אחד",
      "tcap.crossLinks.other": "{count} קישורים צולבים",
      "tcap.t.many": "{count} שיחות השורש האלה נמצאות בתוך חלון הקישור זו של זו, או " +
        "שענפיהן נפגשים, ולכן הן עץ אחד.",
      "tcap.t.one": "שיחת שורש אחת וכל מה שהתקשר אליה.",

      "xlink.prefix": "↳ מקושר גם אל ",
      "xlink.suffix": " — נשמר פעם אחת, ומוצג במקום שבו הושג לראשונה",
      "xlink.goto": "מעבר לשיחה הזו. היא כבר נמצאת בעץ, ולכן נשמרת פעם אחת בלבד.",
      "xlink.here": "השיחה הזו כבר נמצאת בעץ הזה.",

      "row.gapOverlap.t": "חפפה את שיחת ההורה שלה ב‑{gap}",
      "row.gapAfter.t": "באה אחרי שיחת ההורה שלה כעבור {gap}",
      "row.overlap": "חפיפה ",
      "row.kids": "{below} מתחת · {deep} לעומק",
      "row.kids.t": "שיחות בתת‑העץ הזה, וכמה עמוק הוא יורד",
      "row.rep.t": "שני המספרים האלה שוחחו {count} פעמים בעץ הזה; זו שיחה {index} מתוך " +
        "אותו רצף",
      "row.trunc": "נקטע",
      "row.trunc.t": "ילדים שהושמטו בגלל fan_out_limit",

      "empty.noCalls": "אין שיחות בטווח הזמן הזה.",

      "sum.title": "סיכום שכבות",
      "sum.experimental": "ניסיוני",
      "sum.note": "נכתב על ידי מודל שפה מתוך הזיהויים של הצדדים. יש לקרוא זאת ככיוון חקירה, לא כראיה.",
      "sum.layer": "שכבה {layer}",


      "graph.aria": "{count} עצי שיחות עבור הזרע {seed}",
      "graph.cap": "עץ {index} · התחיל ב‑{day} {time} · נמשך {span} · {calls} שיחות",
      "graph.capRoots": " · {roots} שיחות שורש",
      "graph.cap.t": "העץ הזה נמשך מ‑{from} (תחילת השיחה המוקדמת ביותר) עד {to} (סוף " +
        "השיחה המאוחרת ביותר). {calls} שיחות על פני {pairs} זוגות מספרים.",
      "graph.cap.tRoots": " הוא נפתח ב‑{roots} שיחות שורש קרובות מספיק בזמן כדי להיחשב " +
        "אירוע אחד.",

      "th.layer": "שכבה",
      "th.caller": "מתקשר",
      "th.receiver": "נמען",
      "th.start": "התחלה (UTC)",
      "th.end": "סיום",
      "th.duration": "משך",
      "th.gap": "פער",
      "th.gap.t": "הפער משיחת ההורה; ערך שלילי משמעו שהשיחות חפפו",
      "th.repeat": "חזרה",
      "th.repeat.t": "היכן השיחה הזו נופלת מבין השיחות בין אותו זוג בעץ הזה",
      "th.callId": "מזהה שיחה"
    }
  };

  // Set once, by renderViewer, before anything is drawn.
  var L = STRINGS.en, RTL = false;

  function T(key, vars) {
    var text = L[key];
    if (text == null) text = STRINGS.en[key];
    if (text == null) return key;
    if (!vars) return text;
    return text.replace(/\{(\w+)\}/g, function (whole, name) {
      return vars[name] == null ? whole : String(vars[name]);
    });
  }
  /* "<key>.one" for exactly one, "<key>.other" otherwise. {count} is filled in
   * for both, so a language whose singular still names the number can use it. */
  function plural(key, count, vars) {
    var all = { count: count };
    for (var k in vars) all[k] = vars[k];
    return T(key + (count === 1 ? ".one" : ".other"), all);
  }
  /* The physical edge that "the start of the line" means right now. Only the
   * two coordinate-drawn views need it; everything else uses logical CSS. */
  function startEdge() { return RTL ? "right" : "left"; }

  /* -- which way a piece of free text reads ------------------------------
   *
   * An identification is whatever the source put there, so it may be Hebrew in
   * an English page or Latin in a Hebrew one. HTML has a spelling for "work it
   * out from the first strong character" -- <bdi>, or dir="auto" -- and every
   * HTML surface here uses it. SVG cannot: `direction` takes rtl or ltr and
   * nothing else, so for the graph we work it out ourselves.
   *
   * This is not cosmetic. Forced to the wrong direction, a run's TRAILING
   * punctuation is reassigned to the paragraph and jumps to the front:
   * "Farah Haddad,…" comes out as "…,Farah Haddad". */
  var RTL_CHAR = "[\\u0591-\\u07FF\\uFB1D-\\uFDFD\\uFE70-\\uFEFC]";
  var LTR_CHAR = "[A-Za-z\\u00C0-\\u058F\\u0900-\\u1FFF\\u2C00-\\uD7FF\\uF900-\\uFB17]";
  var FIRST_STRONG = new RegExp(RTL_CHAR + "|" + LTR_CHAR);
  var IS_RTL_CHAR = new RegExp(RTL_CHAR);

  function isRtlText(text) {
    var found = String(text == null ? "" : text).match(FIRST_STRONG);
    return !!found && IS_RTL_CHAR.test(found[0]);
  }

  /* Which end of an SVG run to pin to the box's leading edge. text-anchor is
   * resolved in the TEXT's own direction, so a run reading the same way as the
   * page pins its "start"; one reading the other way pins its "end". Both
   * land on the same physical edge, which is the whole point. */
  function anchorFor(textIsRtl) { return RTL === textIsRtl ? "start" : "end"; }

  /* Corner brackets, pointing out to enlarge and in to come back. Inline so
   * the page stays one file that fetches nothing, and drawn in currentColor so
   * they sit on the same ramp as the buttons beside them in either theme. */
  var ICON_STROKE = 'fill="none" stroke="currentColor" stroke-width="1.6" ' +
    'stroke-linecap="round" stroke-linejoin="round"';
  function icon(d) {
    return '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" ' +
      'focusable="false"><path d="' + d + '" ' + ICON_STROKE + "/></svg>";
  }
  var ICON_ENLARGE = icon("M6.5 2H2v4.5M14 6.5V2H9.5M9.5 14H14V9.5M2 9.5V14h4.5");
  var ICON_SHRINK = icon("M2 6.5h4.5V2M14 6.5H9.5V2M9.5 14V9.5H14M6.5 14V9.5H2");

  function pad(n) { return String(n).padStart(2, "0"); }
  function clock(s) {
    var d = new Date(s * 1000);
    return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()) + ":" + pad(d.getUTCSeconds());
  }
  function day(s) { return new Date(s * 1000).toISOString().slice(0, 10); }
  /* Duration in whatever unit fits the scale: seconds, then m/s, then h/m,
   * then d/h. Two units at most, so it stays glanceable. */
  function dur(s) {
    if (s == null) return "—";
    var neg = s < 0; s = Math.abs(s);
    var out;
    if (s < 60) out = Math.round(s) + T("unit.s");
    else if (s < 3600) { var m = Math.floor(s / 60), rs = Math.floor(s % 60);
      out = m + T("unit.m") + (rs ? " " + rs + T("unit.s") : ""); }
    else if (s < 86400) { var h = Math.floor(s / 3600), rm = Math.floor((s % 3600) / 60);
      out = h + T("unit.h") + (rm ? " " + rm + T("unit.m") : ""); }
    else { var d = Math.floor(s / 86400), rh = Math.floor((s % 86400) / 3600);
      out = d + T("unit.d") + (rh ? " " + rh + T("unit.h") : ""); }
    return (neg ? "−" : "") + out;
  }
  function layClass(n) { return "lay-" + Math.min(n, MAXL); }
  function esc(v) {
    return String(v).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function countNodes(n) {
    return 1 + n.children.reduce(function (a, c) { return a + countNodes(c); }, 0);
  }
  function subDepth(n) {
    return 1 + n.children.reduce(function (a, c) { return Math.max(a, subDepth(c)); }, 0);
  }
  /* Every node of a tree, across all of its roots. */
  function treeNodes(t) {
    var out = [];
    t.roots.forEach(function (r) {
      (function walk(n) { out.push(n); n.children.forEach(walk); })(r);
    });
    return out;
  }

  /* The gap the linking rule tests: seconds between a parent call and a child
   * that extends it. Negative means the two calls overlapped -- allowed on
   * purpose, and worth seeing, so it is labelled rather than hidden by Math.abs. */
  function gapOf(parent, child, down) {
    return down ? child.start - parent.end : parent.start - child.end;
  }
  function gapText(g) {
    return (g < 0 ? "−" : "") + dur(Math.abs(g));
  }
  /* The party this call is filed under for the next hop -- the number that
   * gets expanded. Up-trees walk back through callers, down-trees forwards
   * through receivers. */
  function pivotOf(n, down) { return down ? n.receiver : n.caller; }

  /* -- identification ---------------------------------------------------
   *
   * Free text, and sources may omit it, so every reader coalesces to "" and
   * falls back to the number rather than leaving a gap.
   *
   * It is free text in the strong sense: one provider sends a person, another
   * a person and a role, another an employer or an area, and some send all of
   * it in one string. So it runs LONG -- long enough on its own to push the
   * timestamp off a tree row or double the width of a graph box. Every view
   * therefore shows the FIRST FEW WORDS, and hovering shows the whole thing:
   * every view already pops a tooltip on the row, node or edge under the
   * pointer, and those carry it in full.
   *
   * Nothing is actually lost by this. Search still matches the full text (see
   * textKey), the tooltips still show it, and the non-HTML formats -- text,
   * CSV, JSON, DOT -- are never shortened, because none of them has a hover to
   * recover it from. */
  var IDENT_WORDS = 3;      // the rule, everywhere
  var IDENT_CHARS = 24;     // a guard against one pathologically long word

  function shortIdent(ident) {
    var full = String(ident == null ? "" : ident).trim();
    if (!full) return "";
    var cap = IDENT_CHARS;
    var words = full.split(/\s+/);
    var out = words.slice(0, IDENT_WORDS).join(" "), clipped = words.length > IDENT_WORDS;
    if (out.length > cap) {
      // One very long word, or three long ones. Cut at a word boundary if
      // there is one to cut at, otherwise mid-word rather than not at all.
      var cut = out.slice(0, cap).replace(/\s+\S*$/, "");
      out = cut || out.slice(0, cap);
      clipped = true;
    }
    return clipped ? out + "…" : out;
  }

  /* An identification, shortened and isolated. <bdi> is the declarative form
   * of isRtlText: it reads the run's own direction off its first strong
   * character and keeps the surrounding line from reordering it. */
  function identHtml(ident) {
    return "<bdi>" + esc(shortIdent(ident)) + "</bdi>";
  }
  /* A number, isolated and pinned LTR -- it is never prose, and a leading "+"
   * is a neutral the bidi algorithm would otherwise park after the digits. */
  function numberHtml(number) {
    return '<bdi dir="ltr">' + esc(number) + "</bdi>";
  }

  /* A party for the HTML tree card: identification leading, number trailing it
   * a size down -- or the number alone, and primary, when there is none. */
  function partyHtml(number, ident) {
    return ident
      ? '<span class="pid">' + identHtml(ident) + "</span>" +
        '<span class="sid num">' + numberHtml(number) + "</span>"
      : '<span class="pid num">' + numberHtml(number) + "</span>";
  }
  /* The same on one line, for the timeline's label column: "Ident (number)". */
  function partyInline(number, ident) {
    return ident
      ? identHtml(ident) + " (" + numberHtml(number) + ")"
      : numberHtml(number);
  }
  /* "caller → receiver" as one line, with the arrow that points the right way
   * for the reading direction. In an RTL line the caller is laid out on the
   * right, so "←" is what still points from caller to receiver. */
  function pairHtml(a, an, b, bn) {
    return partyInline(a, an) + " " + esc(T("arrow")) + " " + partyInline(b, bn);
  }

  /* Widest tier of ONE tree -- the same measure minimal_tree_width filters on.
   * Deliberately not the widest tier of the whole forest: two unrelated trees
   * that happen to share a layer are not one wide tree, and reporting them as
   * such would not match what the filter did. Counted across every root, so
   * an episode that began with several calls is wide at layer 0, which it is. */
  function treeWidth(t) {
    var per = Object.create(null), max = 0;
    treeNodes(t).forEach(function (x) {
      per[x.layer] = (per[x.layer] || 0) + 1;
      if (per[x.layer] > max) max = per[x.layer];
    });
    return max;
  }

  function ensureStyles() {
    if (document.getElementById("viz-css")) return;
    var s = document.createElement("style");
    s.id = "viz-css";
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  var tip = null;
  function ensureTip() {
    if (tip) return tip;
    tip = document.createElement("div");
    tip.className = "viz-tip";
    tip.setAttribute("role", "tooltip");
    document.body.appendChild(tip);
    return tip;
  }

  window.renderViewer = function (data, root, lang) {
    L = STRINGS[lang] || STRINGS.en;
    RTL = L["dir"] === "rtl";
    ensureStyles();
    var tipEl = ensureTip();
    root.classList.add("viz-root");
    // Standalone the page's own <html dir> already says this; loaded into a
    // host page (the sandbox, an embed) it may not, so say it here too. The
    // tooltip lives on <body>, outside this subtree, and needs it separately.
    root.setAttribute("dir", L["dir"]);
    root.setAttribute("lang", lang || "en");
    tipEl.setAttribute("dir", L["dir"]);

    // Every node gets a stable id and a link to its parent, so a call can be
    // traced back to the seed from whichever view you are looking at.
    // __tree keys a call to the tree it belongs to. Highlighting a number is a
    // question about one tree ("how did it reach the seed here?"), so it needs
    // to know where a call sits, not only what it is.
    /* -- tree scores ------------------------------------------------------
     * An external service scores calls; engine/scores.py folds those into one
     * number per tree and files it under the tree's 1-based position, which is
     * the same number the caption prints. Absent unless the build asked for
     * scores and the deployment has a scoring service, so everything below is
     * a no-op on a payload that has none -- the ordering does not change and
     * no colour is drawn. */
    var SCORES = data.scores || null;
    var SCORE_BY_KEY = Object.create(null);
    if (SCORES) {
      (SCORES.trees || []).forEach(function (s) { SCORE_BY_KEY[s.key] = s; });
    }
    var SCALE_MIN = SCORES && SCORES.scale ? SCORES.scale.min : 0;
    var SCALE_MAX = SCORES && SCORES.scale ? SCORES.scale.max : 100;

    /* The gradient: cold at the bottom of the scale, hot at the top, amber
     * through the middle so the two ends are not the only distinguishable
     * points. The ends are the CONFIGURED scale, never this build's own range
     * -- a colour that meant "worst here" would mean something different in
     * the next build, and the whole value of colouring by score is that red
     * means the same thing every time. Out-of-range scores clamp. */
    var RAMP = [[0x2a, 0x78, 0xd6], [0xe8, 0xc3, 0x3a], [0xc4, 0x34, 0x2b]];

    function scoreFraction(score) {
      var span = SCALE_MAX - SCALE_MIN;
      if (!(span > 0)) return 0;
      return Math.max(0, Math.min(1, (score - SCALE_MIN) / span));
    }

    function scoreColor(score) {
      var t = scoreFraction(score) * (RAMP.length - 1);
      var i = Math.min(Math.floor(t), RAMP.length - 2), k = t - i;
      var a = RAMP[i], b = RAMP[i + 1], rgb = [0, 0, 0];
      for (var c = 0; c < 3; c++) rgb[c] = Math.round(a[c] + (b[c] - a[c]) * k);
      // Perceived luminance picks the text colour: amber in the middle of the
      // ramp is far too light to carry white text.
      var lum = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
      return {
        bg: "rgb(" + rgb.join(",") + ")",
        fg: lum > 0.6 ? "#141414" : "#ffffff",
        // The same colour at low alpha, for washes behind text. Alpha rather
        // than a lightened mix, so it sits correctly on both themes.
        tint: function (a) { return "rgba(" + rgb.join(",") + "," + a + ")"; }
      };
    }

    /* What the service said about one call. null means it said nothing, which
     * is not zero -- see the tree scores. */
    function callScore(callId) {
      if (!SCORES) return null;
      var value = (SCORES.calls || {})[callId];
      return (value === undefined || value === null) ? null : value;
    }

    /* A graph edge stands for EVERY call between one ordered pair, so it folds
     * them the same way a tree folds its calls. Under the default `max` that
     * means one hot call in a bundle paints the whole route hot, which is the
     * point: a bundle must not be able to hide the call worth seeing. */
    function foldScores(values) {
      if (!values.length) return null;
      var how = SCORES && SCORES.aggregate;
      var total = 0, i;
      if (how === "mean" || how === "sum") {
        for (i = 0; i < values.length; i++) total += values[i];
        return how === "mean" ? total / values.length : total;
      }
      return Math.max.apply(null, values);
    }

    function bundleScore(calls) {
      var found = [];
      for (var i = 0; i < calls.length; i++) {
        var value = callScore(calls[i].call_id);
        if (value !== null) found.push(value);
      }
      return foldScores(found);
    }

    /* Paint one row (an indented-view node, or a timeline row) by its call's
     * score. No-op without scores, so an unscored build renders exactly the
     * row it always did. Custom properties rather than inline background, so
     * the .anc/.sel highlight rules can still override by cascade -- what the
     * reader clicked has to stay louder than what the service thought. */
    function paintByScore(el, callId) {
      if (!SCORES) return null;
      var value = callScore(callId);
      if (value === null) {
        el.classList.add("unscored");
        return null;
      }
      var paint = scoreColor(value);
      el.classList.add("scored");
      el.style.setProperty("--sc", paint.bg);
      el.style.setProperty("--sct", paint.tint(0.30));
      return paint;
    }

    /* The leading-edge rail markup for a row. Empty without scores. */
    function railHtml(callId) {
      if (!SCORES) return "";
      var value = callScore(callId);
      if (value === null) {
        return '<span class="srail unscored" title="' +
          esc(T("score.t.callUnscored")) + '"></span>';
      }
      var paint = scoreColor(value);
      return '<span class="srail" style="--sc:' + paint.bg + '" title="' +
        esc(T("score.t.call", { score: Math.round(value * 10) / 10,
                                max: SCALE_MAX })) + '"></span>';
    }

    function rampCss() {
      var stops = RAMP.map(function (c, i) {
        return "rgb(" + c.join(",") + ") " + (i / (RAMP.length - 1)) * 100 + "%";
      });
      // The ramp runs low -> high in the READING direction, so the end labelled
      // with the minimum is the one the eye starts at in either language.
      return "linear-gradient(to " + (RTL ? "left" : "right") + ", " +
        stops.join(", ") + ")";
    }

    /* Trees in display order, each still carrying the index it was built with.
     * Sorting changes the order trees are READ in; it never changes what they
     * are called, so "tree 3" is the same tree in every view and in the JSON.
     * Unscored trees keep their build order and sit after every scored one --
     * they were not judged and found dull, they were not judged. */
    function orderedTrees(f) {
      var list = f.trees.slice();
      if (!SCORES) return list;
      return list.sort(function (a, b) {
        var x = a.__score, y = b.__score;
        var xs = x && x.score !== null && x.score !== undefined;
        var ys = y && y.score !== null && y.score !== undefined;
        if (!xs && !ys) return a.__index - b.__index;
        if (!xs) return 1;
        if (!ys) return -1;
        return y.score - x.score || a.__index - b.__index;
      });
    }

    var flat = [], parentOf = Object.create(null), byId = Object.create(null);
    data.forests.forEach(function (f, fi) {
      f.trees.forEach(function (t, ti) {
        t.__key = fi + ":" + ti;
        // The position the caption prints and the score is filed under. Kept
        // on the tree so sorting cannot separate a tree from its own number.
        t.__index = ti + 1;
        t.__score = SCORE_BY_KEY[fi + ":" + (ti + 1)] || null;
        t.roots.forEach(function (r) {
          (function walk(n, parent) {
            n.__vid = flat.length;
            n.__tree = t.__key;
            flat.push(n);
            byId[n.call_id] = n;
            if (parent) parentOf[n.__vid] = parent;
            n.children.forEach(function (c) { walk(c, n); });
          })(r, null);
        });
      });
    });

    var hasIdents = flat.some(function (n) { return n.caller_name || n.receiver_name; });
    var maxLayer = flat.length ? Math.max.apply(null, flat.map(function (n) { return n.layer; })) : 0;
    var t0 = flat.length ? Math.min.apply(null, flat.map(function (n) { return n.start; })) : 0;
    var t1 = flat.length ? Math.max.apply(null, flat.map(function (n) { return n.end; })) : 1;
    var span = Math.max(t1 - t0, 1);
    var M = data.meta || {};
    var down = M.direction === "down";

    root.innerHTML =
      '<div class="sub"></div><div class="chips"></div><div class="stats"></div>' +
      '<div class="profile"></div>' +
      // Graph leads: who called whom is the question people arrive with, and
      // the diagram answers it before the indented list does.
      '<div class="bar"><div class="tabs" role="tablist">' +
      '<button role="tab" aria-selected="true" data-view="graph">' + esc(T("tab.graph")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="tree">' + esc(T("tab.tree")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="timeline">' + esc(T("tab.timeline")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="table">' + esc(T("tab.table")) + "</button></div>" +
      // The query is a phone number or a call id either way, so the box stays LTR.
      '<input type="search" class="q" dir="ltr" placeholder="' + esc(T("filter.placeholder")) +
      '" aria-label="' + esc(T("filter.aria")) + '">' +
      '<button class="ghost x-expand">' + esc(T("btn.expandAll")) + "</button>" +
      '<button class="ghost x-collapse">' + esc(T("btn.collapseAll")) + "</button>" +
      '<button class="ghost x-reset" title="' + esc(T("btn.reset.t")) + '">' +
      esc(T("btn.reset")) + "</button>" +
      '<button class="ghost icon x-big" aria-pressed="false" style="margin-inline-start:auto" ' +
      'aria-label="' + esc(T("btn.enlarge")) + '" ' +
      'title="' + esc(T("btn.enlarge.t")) + '">' +
      ICON_ENLARGE + "</button></div>" +
      '<div class="legend"></div><div class="lineage idle"></div><div class="panel"></div>';

    var $ = function (s) { return root.querySelector(s); };
    var panel = $(".panel");
    // Where the reader has dragged each graph number, keyed tree|number, so a
    // hand-arranged layout survives switching views and re-rendering.
    var moved = Object.create(null);

    $(".sub").textContent = T(M.direction === "down" ? "sub.down" : "sub.up");

    $(".chips").innerHTML = [
      // The range is two timestamps: an LTR run whatever the language, so it
      // keeps its own arrow and is isolated from the surrounding direction.
      ["chip.range", '<bdi dir="ltr">' + esc(M.start_time) + " → " + esc(M.end_time) + "</bdi>"],
      ["chip.window", dur(M.window)],
      ["chip.maxLayers", M.max_layers],
      ["chip.minCall", dur(M.minimal_call_length)],
      ["chip.minLayers", M.minimal_tree_layers || undefined],
      ["chip.minWidth", M.minimal_tree_width || undefined],
      ["chip.direction", T(M.direction === "down" ? "dir.oneToMany" : "dir.manyToOne")]
    ].filter(function (kv) { return kv[1] !== undefined; })
      // The range is already markup (see above); everything else is a value
      // that still has to be escaped.
      .map(function (kv) { return [kv[0], kv[0] === "chip.range" ? kv[1] : esc(kv[1])]; })
      .map(function (kv) {
        return '<span class="chip">' + esc(T(kv[0])) + " <b>" + kv[1] + "</b></span>";
      })
      .join("");

    var numbers = {};
    flat.forEach(function (n) { numbers[n.caller] = 1; numbers[n.receiver] = 1; });
    var truncated = flat.filter(function (n) { return n.truncated; }).length;
    var tiles = [
      ["stat.calls", flat.length],
      ["stat.trees", data.forests.reduce(function (a, f) { return a + f.trees.length; }, 0)],
      ["stat.depth", flat.length ? maxLayer + 1 : 0],
      ["stat.numbers", Object.keys(numbers).length],
      ["stat.span", flat.length ? dur(span) : "—"]
    ];
    var perLayer = [];
    flat.forEach(function (n) { perLayer[n.layer] = (perLayer[n.layer] || 0) + 1; });
    var tallest = perLayer.length ? Math.max.apply(null, perLayer) : 0;

    var widest = 0;
    data.forests.forEach(function (f) {
      f.trees.forEach(function (t) { widest = Math.max(widest, treeWidth(t)); });
    });
    tiles.push(["stat.width", widest]);
    if (truncated) tiles.push(["stat.truncated", truncated]);
    if (M.trees_filtered) tiles.push(["stat.filtered", M.trees_filtered]);
    if (M.roots_merged) tiles.push(["stat.merged", M.roots_merged]);
    if (M.cross_links) tiles.push(["stat.crossLinks", M.cross_links]);
    $(".stats").innerHTML = tiles.map(function (kv) {
      return '<div class="stat" title="' + esc(T(kv[0] + ".t")) + '">' +
        '<div class="v">' + esc(kv[1]) + '</div><div class="k">' +
        esc(T(kv[0])) + "</div></div>";
    }).join("");

    // Calls per layer: how the forest fans out, and where it stops.
    if (flat.length) {
      $(".profile").innerHTML = '<span class="ptitle">' + esc(T("profile.title")) + "</span>" +
        perLayer.map(function (count, layer) {
          var h = Math.max(Math.round((count / tallest) * 42), 2);
          return '<div class="pcol" title="' +
            esc(T("profile.col", { layer: layer, count: count })) + '">' +
            '<span class="pn">' + count + "</span>" +
            '<span class="pbar ' + layClass(layer) + '" style="height:' + h + 'px"></span>' +
            '<span class="pl">' + esc(T("profile.layer", { layer: layer })) + "</span></div>";
        }).join("");
    } else {
      $(".profile").hidden = true;
    }

    // identity is never colour-alone: every layer is also named
    $(".legend").innerHTML = "<span>" + esc(T("legend.layer")) + '</span><div class="items">' +
      Array.from({ length: maxLayer + 1 }, function (_, i) {
        return '<span class="item"><span class="sw ' + layClass(i) + '"></span>' +
          (i === 0 ? esc(T("legend.root")) : i) + "</span>";
      }).join("") + "</div>" +
      '<span style="margin-inline-start:auto">' + esc(T("legend.hint")) + "</span>";

    /* One party in a tooltip: its identification in full when there is one,
     * else its number. Each is isolated, and a bare number is pinned LTR --
     * an identification is prose and follows the page, a number never does. */
    function tipParty(number, ident) {
      return ident
        ? "<bdi>" + esc(ident) + "</bdi>"
        : '<bdi dir="ltr">' + esc(number) + "</bdi>";
    }
    /* The tip's heading: who this call was between, each party named the way
     * the views name it. The arrow follows the reading direction, because the
     * heading is no longer a uniformly LTR run of two numbers. */
    function tipHead(a, an, b, bn) {
      return "<b>" + tipParty(a, an) + " " + esc(T("arrow")) + " " +
        tipParty(b, bn) + "</b>";
    }

    function showTip(e, n) {
      // The numbers, now that the heading leads with the identification.
      var kv = [[T("tip.caller"), '<bdi dir="ltr">' + esc(n.caller) + "</bdi>"],
                [T("tip.receiver"), '<bdi dir="ltr">' + esc(n.receiver) + "</bdi>"]];
      kv.push([T("tip.start"), clock(n.start)], [T("tip.end"), clock(n.end)],
              [T("tip.duration"), dur(n.duration_sec)], [T("tip.layer"), n.layer],
              [T("tip.callId"), esc(n.call_id)]);
      if (n.repeat_count > 1) {
        kv.push([T("tip.thisPair"),
                 esc(T("tip.thisPair.v", { index: n.repeat_index, count: n.repeat_count }))]);
      }
      if (n.also_links_to && n.also_links_to.length) {
        kv.push([T("tip.alsoLinks"), n.also_links_to.map(function (id) {
          return "#" + esc(id);
        }).join(", ")]);
      }
      if (n.truncated) kv.push([T("tip.truncated"), esc(T("tip.truncated.v"))]);
      tipEl.innerHTML = tipHead(n.caller, n.caller_name, n.receiver, n.receiver_name) +
        kv.map(function (kv) {
          return '<div class="r"><span>' + esc(kv[0]) + "</span><span>" + kv[1] + "</span></div>";
        }).join("");
      tipEl.style.opacity = 1;
      tipEl.style.left = Math.min(e.clientX + 14, window.innerWidth - 290) + "px";
      tipEl.style.top = Math.min(e.clientY + 14, window.innerHeight - tipEl.offsetHeight - 10) + "px";
    }
    function hideTip() { tipEl.style.opacity = 0; }
    function bindTip(el, n) {
      el.addEventListener("mousemove", function (e) { showTip(e, n); });
      el.addEventListener("mouseleave", hideTip);
    }
    // A number/person node in the graph view: its identity and how many calls
    // it placed and took. (Calls themselves are the edges, tipped via showTip.)
    function placeTip(e) {
      tipEl.style.opacity = 1;
      tipEl.style.left = Math.min(e.clientX + 14, window.innerWidth - 290) + "px";
      tipEl.style.top = Math.min(e.clientY + 14, window.innerHeight - tipEl.offsetHeight - 10) + "px";
    }
    function bindNodeTip(el, info) {
      el.addEventListener("mousemove", function (e) {
        // The number gets its own row only when the heading is something else;
        // otherwise it would be printed twice, a line apart.
        tipEl.innerHTML = "<b>" + tipParty(info.num, info.ident) + "</b>" +
          (info.ident
            ? '<div class="r"><span>' + esc(T("tip.number")) +
              '</span><span><bdi dir="ltr">' + esc(info.num) + "</bdi></span></div>"
            : "") +
          '<div class="r"><span>' + esc(T("tip.placed")) + "</span><span>" + info.out + "</span></div>" +
          '<div class="r"><span>' + esc(T("tip.received")) + "</span><span>" + info["in"] + "</span></div>";
        placeTip(e);
      });
      el.addEventListener("mouseleave", hideTip);
    }
    // A graph EDGE: one call, or several between the same pair bundled into one.
    // When bundled it reports the run length and the combined time span.
    function bindEdgeTip(el, bd) {
      el.addEventListener("mousemove", function (e) {
        var rep = bd.calls[0];
        var kv = [[T("tip.caller"), '<bdi dir="ltr">' + esc(bd.from) + "</bdi>"],
                  [T("tip.receiver"), '<bdi dir="ltr">' + esc(bd.to) + "</bdi>"]];
        if (bd.count > 1) {
          kv.push([T("tip.inARow"), String(bd.count)]);
          kv.push([T("tip.first"), clock(bd.t0)], [T("tip.last"), clock(bd.t1)]);
          kv.push([T("tip.totalTalk"), dur(bd.talk)]);
        } else {
          kv.push([T("tip.start"), clock(rep.start)], [T("tip.end"), clock(rep.end)],
                  [T("tip.duration"), dur(rep.duration_sec)]);
          if (rep.truncated) kv.push([T("tip.truncated"), esc(T("tip.truncated.v"))]);
        }
        if (bd.relayGap != null) {
          kv.push([T("tip.gapToParent"), bd.relayGap < 0
            ? esc(T("tip.overlapValue", { gap: dur(-bd.relayGap) })) : dur(bd.relayGap)]);
        }
        kv.push([T("tip.layer"), rep.layer]);
        tipEl.innerHTML =
          tipHead(bd.from, rep.caller_name, bd.to, rep.receiver_name) +
          kv.map(function (x) {
            return '<div class="r"><span>' + esc(x[0]) + "</span><span>" + x[1] + "</span></div>";
          }).join("");
        placeTip(e);
      });
      el.addEventListener("mouseleave", hideTip);
    }
    function textKey(n) {
      return (n.caller + " " + (n.caller_name || "") + " " +
              n.receiver + " " + (n.receiver_name || "") + " " +
              n.call_id).toLowerCase();
    }

    /* -- selection: two questions, two answers ----------------------------
     *
     * Clicking a NUMBER asks "how did this reach the seed?" -- every call on a
     * path between the two lights up, and only inside the tree you clicked in.
     * The same number in another tree is a different episode and stays dim,
     * which is the whole point of trees being disjoint.
     *
     * Clicking a CALL asks "what else did these two say to each other?" --
     * every call between the same pair lights up, across every tree. That is
     * the run the ×N edge badge counts, and it reads in either direction:
     * A calling B and B calling A is one relationship, not two.
     */

    var selection = null;  // {kind:"number", num, tree} | {kind:"pair", key, a, b}

    function pairKey(a, b) { return a < b ? a + " " + b : b + " " + a; }

    function ancestry(n) {
      var chain = [], cur = n;
      while (cur) { chain.unshift(cur); cur = parentOf[cur.__vid]; }
      return chain;
    }

    /* The track: every call joining `num` to the seed inside one tree. A
     * number can be reached by more than one call, so this is the union of all
     * their chains -- the whole way back, not an arbitrary one of them. */
    function trackFor(num, treeKey) {
      var direct = flat.filter(function (n) {
        return n.__tree === treeKey && (n.caller === num || n.receiver === num);
      });
      var lit = Object.create(null), strong = Object.create(null);
      direct.forEach(function (n) {
        strong[n.__vid] = 1;
        ancestry(n).forEach(function (a) { lit[a.__vid] = 1; });
      });
      return { lit: lit, strong: strong, direct: direct };
    }

    function callsInPair(key) {
      return flat.filter(function (n) { return pairKey(n.caller, n.receiver) === key; });
    }

    function clearSelection() { selection = null; applyHighlight(); }

    /* Fill the strip without ever changing its size.
     *
     * The Clear button is always written, because it is the tallest thing in
     * there and so the thing that sets the height; when nothing is selected it
     * is merely invisible. Everything else goes inside .lbody, which scrolls
     * sideways, so a long chain cannot wrap onto a second line and push the
     * views below it down.
     */
    function fillStrip(body, idle) {
      var el = $(".lineage");
      el.classList.toggle("idle", !!idle);
      el.innerHTML = '<div class="lbody">' + body + "</div>" +
        '<button class="ghost x-clear"' +
        (idle ? ' tabindex="-1" aria-hidden="true"' : "") + ">" + esc(T("lin.clear")) + "</button>";
      el.querySelector(".x-clear").addEventListener("click", clearSelection);
    }

    function renderSelection(chain) {
      if (!selection) {
        fillStrip("<span>" + esc(T("lin.track")) + "</span>" +
          '<span class="sep">' + esc(T("lin.idle")) + "</span>", true);
        return;
      }

      if (selection.kind === "pair") {
        var calls = callsInPair(selection.key), trees = Object.create(null);
        calls.forEach(function (n) { trees[n.__tree] = 1; });
        var nTrees = Object.keys(trees).length;
        var when = calls.length > 1
          ? T("lin.pairWhen", {
              first: clock(Math.min.apply(null, calls.map(function (c) { return c.start; }))),
              last: clock(Math.max.apply(null, calls.map(function (c) { return c.end; })))
            })
          : "";
        fillStrip("<span>" + esc(T("lin.pair")) + "</span>" +
          '<span class="hop"><b><bdi dir="ltr">' + esc(selection.a) + "</bdi></b></span>" +
          '<span class="sep">↔</span>' +
          '<span class="hop"><b><bdi dir="ltr">' + esc(selection.b) + "</bdi></b></span>" +
          '<span class="sep">' +
          esc(T("lin.pairSummary", { calls: calls.length, trees: nTrees, when: when })) +
          "</span>");
      } else {
        var seed = chain.length ? (down ? chain[0].caller : chain[0].receiver) : "";
        var hops = chain.map(function (n, i) {
          var hop = '<span class="hop"><span class="sw ' + layClass(n.layer) + '"></span>' +
            '<b><bdi dir="ltr">' + esc(pivotOf(n, down)) + "</bdi></b></span>";
          if (i === 0) return hop;
          var g = gapOf(chain[i - 1], n, down);
          return '<span class="sep">—' +
            (g < 0 ? " " + esc(T("lin.overlap")) + " " : " ") + gapText(g) + "—</span>" + hop;
        });
        // The chain runs away from the seed, so in an RTL strip -- which is
        // laid out right to left -- the marker that means "outwards" flips too.
        var outwards = down ? (RTL ? "←" : "→") : (RTL ? "→" : "←");
        fillStrip("<span>" + esc(T("lin.track")) + "</span>" +
          '<span class="hop"><b><bdi dir="ltr">' + esc(seed) + "</bdi></b></span>" +
          '<span class="sep">' + outwards + "</span>" + hops.join("") +
          '<span class="sep">' +
          esc(T("lin.hops", { hops: Math.max(chain.length - 1, 0) })) + "</span>");
      }
    }

    function applyHighlight() {
      var lit = Object.create(null), strong = Object.create(null);
      var litNums = Object.create(null), strongNums = Object.create(null);
      var treeKey = null, chain = [];

      if (selection && selection.kind === "number") {
        treeKey = selection.tree;
        var track = trackFor(selection.num, treeKey);
        lit = track.lit;
        strong = track.strong;
        Object.keys(lit).forEach(function (vid) {
          litNums[flat[vid].caller] = 1;
          litNums[flat[vid].receiver] = 1;
        });
        strongNums[selection.num] = 1;
        // The shallowest call touching the number stands for the hop list.
        var rep = track.direct.slice().sort(function (a, b) {
          return a.layer - b.layer || a.start - b.start;
        })[0];
        if (rep) chain = ancestry(rep);
      } else if (selection && selection.kind === "pair") {
        callsInPair(selection.key).forEach(function (n) {
          lit[n.__vid] = 1;
          strong[n.__vid] = 1;
        });
        strongNums[selection.a] = 1;
        strongNums[selection.b] = 1;
      }

      // A graph edge bundles several calls, so it answers for all of them.
      root.querySelectorAll("[data-vid]").forEach(function (el) {
        var vids = el.dataset.vids ? el.dataset.vids.split(",") : [el.dataset.vid];
        var isStrong = vids.some(function (v) { return strong[v]; });
        el.classList.toggle("sel", isStrong);
        el.classList.toggle("anc", !isStrong && vids.some(function (v) { return lit[v]; }));
      });

      // Number nodes carry data-node (graph view only; a no-op elsewhere). A
      // number highlight is confined to its tree; a pair highlight is not.
      root.querySelectorAll("[data-node]").forEach(function (el) {
        var here = treeKey === null || el.dataset.tree === treeKey;
        var num = el.dataset.node;
        el.classList.toggle("sel", here && !!strongNums[num]);
        el.classList.toggle("anc", here && !strongNums[num] && !!litNums[num]);
      });

      renderSelection(chain);
    }

    /* Never leave a selection hidden inside a collapsed branch. */
    function revealInTree(vid) {
      var el = root.querySelector('.tree [data-vid="' + vid + '"]');
      var li = el ? el.closest("li") : null;
      while (li) {
        li.classList.remove("collapsed");
        var b = li.querySelector(".tw");
        if (b) { b.textContent = "−"; b.setAttribute("aria-expanded", "true"); }
        li = li.parentElement ? li.parentElement.closest("li") : null;
      }
    }

    function pickPair(n) {
      var key = pairKey(n.caller, n.receiver);
      var same = selection && selection.kind === "pair" && selection.key === key;
      selection = same ? null : { kind: "pair", key: key, a: n.caller, b: n.receiver };
      if (selection) revealInTree(n.__vid);
      applyHighlight();
    }

    function hasNumber(num, treeKey) {
      return !!selection && selection.kind === "number" &&
        selection.num === num && selection.tree === treeKey;
    }

    function pickNumber(num, treeKey) {
      selection = hasNumber(num, treeKey)
        ? null
        : { kind: "number", num: num, tree: treeKey };
      applyHighlight();
    }

    function bindPick(el, n) {
      el.addEventListener("click", function (e) {
        if (e.target.closest(".tw")) return;   // the collapse toggle is not a selection
        pickPair(n);
      });
    }

    /* Dragging a number in the graph -- and selecting it.
     *
     * The layered grid is a starting point, not an answer: a hub with a dozen
     * edges, or two trees whose numbers happen to land in the same row, are
     * unreadable until you pull something clear. Only the edges touching the
     * dragged number are recomputed, so this stays smooth on a large forest.
     *
     * Both gestures start with the same press, so they are resolved here
     * rather than through a `click` listener: preventDefault() on pointerdown
     * is what keeps a drag from selecting text, and it also suppresses the
     * compatibility click, so a node bound the ordinary way would highlight
     * late or not at all. Instead:
     *
     *   press an unhighlighted number  -> highlight it NOW, before any motion
     *   drag on from there             -> it stays highlighted while it moves
     *   press and release a highlighted one, without moving -> clear it
     *
     * A drag must never read as a click, so 3px of movement is the line
     * between "I moved this" and "I picked this".
     */
    function bindDrag(g, r, svg, w, h, treeKey, relayout) {
      var pid = null, sx = 0, sy = 0, ox = 0, oy = 0, wasOn = false;

      // The SVG may be laid out narrower than its viewBox; pointer deltas are
      // in screen pixels and node coordinates are in viewBox units.
      function scale() {
        var box = svg.getBoundingClientRect ? svg.getBoundingClientRect() : null;
        return box && box.width ? box.width / w : 1;
      }

      g.addEventListener("pointerdown", function (e) {
        if (e.button) return;
        pid = e.pointerId;
        sx = e.clientX; sy = e.clientY;
        ox = r.dx; oy = r.dy;
        g.__dragged = false;
        // Highlight on the press itself. Waiting for the release would make a
        // click feel like it had not registered.
        wasOn = hasNumber(r.num, treeKey);
        if (!wasOn) pickNumber(r.num, treeKey);
        if (g.setPointerCapture) g.setPointerCapture(pid);
        g.classList.add("dragging");
        e.preventDefault();
      });

      g.addEventListener("pointermove", function (e) {
        if (pid === null || e.pointerId !== pid) return;
        var k = scale() || 1;
        var dx = (e.clientX - sx) / k, dy = (e.clientY - sy) / k;
        if (!g.__dragged && (Math.abs(dx) > 3 || Math.abs(dy) > 3)) {
          g.__dragged = true;
          hideTip();
        }
        if (!g.__dragged) return;
        // Kept on the canvas: SVG clips its overflow, so a node dragged past
        // the edge would vanish with no way back but Reset layout.
        r.dx = Math.min(Math.max(ox + dx, -r.bx), w - NODE_W - r.bx);
        r.dy = Math.min(Math.max(oy + dy, -r.by), h - NODE_H - r.by);
        g.setAttribute("transform", "translate(" + r.dx + "," + r.dy + ")");
        relayout(r);
      });

      function release(e) {
        if (pid === null || (e && e.pointerId !== pid)) return;
        if (g.releasePointerCapture) {
          try { g.releasePointerCapture(pid); } catch (err) { /* already gone */ }
        }
        pid = null;
        g.classList.remove("dragging");
        if (g.__dragged) {
          moved[treeKey + "|" + r.num] = { dx: r.dx, dy: r.dy };
          $(".x-reset").hidden = false;
        } else if (wasOn) {
          pickNumber(r.num, treeKey);   // pressing the lit one again clears it
        }
      }
      g.addEventListener("pointerup", release);
      g.addEventListener("pointercancel", release);
    }

    /* The hop summaries for one seed, if the build produced any.
     *
     * Rendered once per seed rather than once per view, so the same paragraph
     * appears above the graph, the tree, the timeline and the table without
     * each renderer having to know about it. Keys are
     * "<forest>:<tree>:<layer>:<number>" (engine/summary.py), which is all the
     * ordering information needed -- tree, then layer, then whoever expanded.
     */
    function summaryBlock(forestIndex) {
      var all = data.summaries || {};
      var rows = Object.keys(all).map(function (key) {
        var parts = key.split(":");
        return {
          forest: parts[0], tree: Number(parts[1]), layer: Number(parts[2]),
          sentence: all[key]
        };
      }).filter(function (r) { return r.forest === String(forestIndex); });

      if (!rows.length) return null;
      rows.sort(function (a, b) { return a.tree - b.tree || a.layer - b.layer; });

      // Layer numbers restart at 0 for every tree, so without a caption the
      // list reads as one sequence that inexplicably counts backwards. Only
      // shown when there is more than one tree to tell apart.
      var trees = {};
      rows.forEach(function (r) { trees[r.tree] = 1; });
      var manyTrees = Object.keys(trees).length > 1;

      var body = "", lastTree = null;
      rows.forEach(function (r) {
        if (manyTrees && r.tree !== lastTree) {
          body += '<div class="sumtree">' + esc(T("tcap.tree", { index: r.tree })) + "</div>";
          lastTree = r.tree;
        }
        body += '<div class="sumrow"><span class="lay ' + layClass(r.layer) +
          '" title="' + esc(T("sum.layer", { layer: r.layer })) + '">' + r.layer +
          "</span><span>" + esc(r.sentence) + "</span></div>";
      });

      var el = document.createElement("div");
      el.className = "sums";
      el.innerHTML = '<div class="sums-h">' + esc(T("sum.title")) +
        '<span class="tagx">' + esc(T("sum.experimental")) + "</span></div>" +
        body +
        '<div class="sums-h" style="margin:8px 0 0">' + esc(T("sum.note")) + "</div>";
      return el;
    }

    function seedBlock(f, body) {
      var wrap = document.createElement("div");
      wrap.className = "seed";
      var count = f.trees.reduce(function (a, t) { return a + t.calls; }, 0);
      var roots = f.trees.reduce(function (a, t) { return a + t.root_count; }, 0);
      wrap.innerHTML = '<div class="seed-h"><bdi dir="ltr">' + esc(f.seed) + "</bdi></div>" +
        '<div class="seed-s">' +
        esc(T("seed.summary", { trees: f.trees.length, calls: count })) +
        (roots > f.trees.length ? esc(T("seed.roots", { roots: roots })) : "") + "</div>";
      // Once, above the first seed: the key to the colours below it.
      if (data.forests.indexOf(f) === 0) {
        var legend = scoreLegend();
        if (legend) wrap.appendChild(legend);
      }
      var summary = summaryBlock(data.forests.indexOf(f));
      if (summary) wrap.appendChild(summary);
      wrap.appendChild(body);
      return wrap;
    }

    /* One tree's caption: what it is made of, so a tree holding several roots
     * reads as the single episode it is rather than as a run-on list. */
    function treeCaption(t) {
      var el = document.createElement("div");
      el.className = "tcap";
      var bits = [plural("tcap.calls", t.calls)];
      if (t.root_count > 1) bits.push(T("tcap.roots", { count: t.root_count }));
      bits.push(plural("tcap.tiers", t.layers + 1));
      bits.push(T("tcap.width", { count: t.width }));
      if (t.cross_links) bits.push(plural("tcap.crossLinks", t.cross_links));
      el.innerHTML = "<b>" + esc(T("tcap.tree", { index: t.__index })) + "</b> · " +
        esc(bits.join(" · ")) + scoreBadge(t);
      el.title = t.root_count > 1
        ? T("tcap.t.many", { count: t.root_count })
        : T("tcap.t.one");
      if (SCORES) {
        var s = t.__score;
        var scored = s && s.score !== null && s.score !== undefined;
        // The rail carries the colour the badge does, so a column of captions
        // reads as a ranking at a glance without reading any of the numbers.
        if (scored) el.style.borderInlineStartColor = scoreColor(s.score).bg;
        else el.classList.add("unscored");
      }
      return el;
    }

    /* Spelled out one branch per aggregate, rather than building the key by
     * concatenation, so all three appear as literals and stay covered by the
     * guard that fails the build on a key present in one language and missing
     * from the other. A computed key is invisible to that guard -- and to the
     * guard's own regex, which reads this file as text, comments included --
     * so a half-translation would ship in silence. */
    function aggregateWord() {
      var how = SCORES && SCORES.aggregate;
      if (how === "mean") return T("score.how.mean");
      if (how === "sum") return T("score.how.sum");
      return T("score.how.max");
    }

    /* The score, as a pill. Empty string when this build has no scores at all,
     * so a caption on an unscored build is byte-for-byte what it always was. */
    function scoreBadge(t) {
      if (!SCORES) return "";
      var s = t.__score;
      if (!s || s.score === null || s.score === undefined) {
        return '<span class="tscore unscored" title="' +
          esc(T("score.t.unscored")) + '">' + esc(T("score.unscored")) + "</span>";
      }
      var shown = Math.round(s.score * 10) / 10;
      var paint = scoreColor(s.score);
      // Coverage is shown whenever the service scored only part of the tree:
      // a number folded from 3 of 40 calls deserves to be read as one.
      var partial = s.scored_calls < s.total_calls
        ? T("score.coverage", { scored: s.scored_calls, total: s.total_calls })
        : "";
      return '<span class="tscore big" style="background:' + paint.bg +
        ";color:" + paint.fg + '" title="' + esc(T("score.t.scored", {
          score: shown, max: SCALE_MAX, scored: s.scored_calls,
          total: s.total_calls, how: aggregateWord()
        })) + '">' + esc(T("score.badge", { score: shown })) +
        '<span class="tcov">' + esc(partial) + "</span></span>";
    }

    /* Said once per page, above the first seed: what the colours mean, which
     * end is which, and anything the scoring run failed to do. A gradient with
     * no key is decoration. */
    function scoreLegend() {
      if (!SCORES) return null;
      var el = document.createElement("div");
      var unscored = (SCORES.trees || []).filter(function (s) {
        return s.score === null || s.score === undefined;
      }).length;
      var notes = "";
      if (SCORES.error) {
        notes += '<div class="snote">' +
          esc(T("score.failed", { reason: SCORES.error })) + "</div>";
      }
      if (unscored) {
        notes += '<div class="snote">' +
          esc(T("score.partial", { count: unscored })) + "</div>";
      }
      el.innerHTML =
        '<div class="slegend"><span>' + esc(T("score.legend")) + "</span>" +
        '<span class="lend">' + esc(String(SCALE_MIN)) + "</span>" +
        '<span class="sramp" style="background:' + rampCss() + '"></span>' +
        '<span class="lend">' + esc(String(SCALE_MAX)) + "</span></div>" + notes;
      return el;
    }

    /* A call this node also links to is already in the tree under another
     * parent. Drawing it again would report one call as two, so it is named
     * here and stays clickable: picking it jumps to where it really sits. */
    function xlinkLi(targets) {
      var li = document.createElement("li");
      li.className = "xl";
      var row = document.createElement("div");
      row.className = "xlink";
      row.dataset.text = targets.join(" ").toLowerCase();
      row.appendChild(document.createTextNode(T("xlink.prefix")));
      targets.forEach(function (id, i) {
        if (i) row.appendChild(document.createTextNode(", "));
        var target = byId[id];
        var chip = document.createElement("button");
        chip.className = "xchip";
        chip.dir = "ltr";
        chip.textContent = "#" + id;
        chip.title = target ? T("xlink.goto") : T("xlink.here");
        if (target) {
          chip.addEventListener("click", function () { pickPair(target); });
        }
        row.appendChild(chip);
      });
      row.appendChild(document.createTextNode(T("xlink.suffix")));
      li.appendChild(row);
      return li;
    }

    function treeLi(n) {
      var li = document.createElement("li");
      var row = document.createElement("div");
      row.className = "node";
      row.dataset.text = textKey(n);
      row.dataset.vid = n.__vid;
      var kids = n.children.length;
      var extra = n.also_links_to && n.also_links_to.length ? n.also_links_to : null;
      var opens = kids || extra;   // a node with only extra links still unfolds
      var parent = parentOf[n.__vid];
      var gap = parent ? gapOf(parent, n, down) : null;
      paintByScore(row, n.call_id);
      row.innerHTML =
        '<button class="tw' + (opens ? "" : " leaf") + '" aria-expanded="true">' + (opens ? "−" : "") + "</button>" +
        railHtml(n.call_id) +
        '<span class="sw ' + layClass(n.layer) + '"></span>' +
        // The row is an inline-flex, so in RTL the caller sits on the right and
        // the arrow between them has to point the other way to still mean
        // "called". T("arrow") is that flip.
        partyHtml(n.caller, n.caller_name) + '<span class="arr">' + T("arrow") + "</span>" +
        partyHtml(n.receiver, n.receiver_name) +
        '<span class="meta">' + clock(n.start) + " · " + dur(n.duration_sec) + "</span>" +
        (gap === null ? ""
          : '<span class="gap' + (gap < 0 ? " ov" : "") + '" title="' +
            esc(gap < 0 ? T("row.gapOverlap.t", { gap: gapText(-gap) })
                        : T("row.gapAfter.t", { gap: gapText(gap) })) +
            '">' + (gap < 0 ? esc(T("row.overlap")) : "+") + gapText(gap) + "</span>") +
        (kids
          ? '<span class="kids" title="' + esc(T("row.kids.t")) + '">' +
            esc(T("row.kids", { below: countNodes(n) - 1, deep: subDepth(n) - 1 })) + "</span>"
          : "") +
        (n.repeat_count > 1
          ? '<span class="rep" title="' +
            esc(T("row.rep.t", { count: n.repeat_count, index: n.repeat_index })) + '">×' +
            n.repeat_index + "/" + n.repeat_count + "</span>"
          : "") +
        '<span class="cid" dir="ltr">#' + esc(n.call_id) + "</span>" +
        (n.truncated
          ? '<span class="trunc" title="' + esc(T("row.trunc.t")) + '">' +
            esc(T("row.trunc")) + "</span>"
          : "");
      bindTip(row, n);
      bindPick(row, n);
      li.appendChild(row);
      if (opens) {
        var ul = document.createElement("ul");
        if (extra) ul.appendChild(xlinkLi(extra));
        n.children.forEach(function (c) { ul.appendChild(treeLi(c)); });
        li.appendChild(ul);
        row.querySelector(".tw").addEventListener("click", function () {
          var now = li.classList.toggle("collapsed");
          this.textContent = now ? "+" : "−";
          this.setAttribute("aria-expanded", String(!now));
        });
      }
      return li;
    }

    function renderTree() {
      panel.innerHTML = "";
      data.forests.forEach(function (f) {
        var box = document.createElement("div");
        box.className = "tree";
        if (!f.trees.length) {
          box.innerHTML = '<div class="empty">' + esc(T("empty.noCalls")) + "</div>";
        } else {
          orderedTrees(f).forEach(function (t) {
            box.appendChild(treeCaption(t));
            var ul = document.createElement("ul");
            t.roots.forEach(function (r) { ul.appendChild(treeLi(r)); });
            box.appendChild(ul);
          });
        }
        panel.appendChild(seedBlock(f, box));
      });
    }

    /* -- node-link graph -------------------------------------------------
     * The indented list is precise but reads one line at a time; branching
     * structure only really shows as a diagram. Layered left-to-right: one
     * column per layer, leaves taking a row each and parents centred on their
     * children -- enough for the shapes that matter here (a hub fanning out, a
     * chain running deep) without a layout library, which could not be loaded
     * offline anyway.
     */
    var SVGNS = "http://www.w3.org/2000/svg";
    // NODE_W is set by what has to fit inside it: the first few words of an
    // identification, and the phone number under it. DX keeps the same gap
    // between columns for the edges to curve through.
    var NODE_W = 176, NODE_H = 30, DX = 262, DY = 38, PAD = 12;

    function svgEl(name, attrs) {
      var el = document.createElementNS(SVGNS, name);
      for (var k in attrs) el.setAttribute(k, attrs[k]);
      return el;
    }

    /* " · score 90" appended to an SVG caption, painted with the tree's own
     * gradient colour. No-op on a build without scores, so an unscored page
     * draws exactly the caption it always drew. */
    function appendScoreTspan(textEl, tree) {
      if (!SCORES) return;
      var s = tree.__score;
      var scored = s && s.score !== null && s.score !== undefined;
      var span = svgEl("tspan", {
        // Unscored takes the muted fill, never the cold end of the ramp.
        fill: scored ? scoreColor(s.score).bg : "var(--muted)",
        "font-weight": scored ? 700 : 500
      });
      span.textContent = "  ·  " + (scored
        ? T("score.badge", { score: Math.round(s.score * 10) / 10 })
        : T("score.unscored"));
      textEl.appendChild(span);
    }

    /* The graph is a canvas, not a picture: numbers can be moved, the empty
     * space between them is a place rather than a margin. So it behaves like
     * one -- drag the background to pan around a forest wider than the frame,
     * and click the background to put everything down. */
    function bindCanvas(box) {
      var pid = null, sx = 0, sy = 0, sl = 0, st = 0, panned = false;

      box.addEventListener("pointerdown", function (e) {
        if (e.button || e.target.closest(".gnode, .gedge")) return;
        pid = e.pointerId;
        sx = e.clientX; sy = e.clientY;
        sl = box.scrollLeft; st = box.scrollTop;
        panned = false;
        if (box.setPointerCapture) box.setPointerCapture(pid);
        // Cancelling the press is what stops the drag from turning into a text
        // selection across the captions and labels it passes over. The pan and
        // the click-to-clear are both driven from pointer events, so nothing
        // here depends on the compatibility mouse events this suppresses.
        e.preventDefault();
      });

      box.addEventListener("pointermove", function (e) {
        if (pid === null || e.pointerId !== pid) return;
        var dx = e.clientX - sx, dy = e.clientY - sy;
        if (!panned && (Math.abs(dx) > 3 || Math.abs(dy) > 3)) {
          panned = true;
          box.classList.add("panning");
          hideTip();
          // A selection made BEFORE the drag would otherwise extend as the
          // pointer moves, which preventDefault cannot undo retroactively.
          var chosen = window.getSelection && window.getSelection();
          if (chosen && !chosen.isCollapsed) chosen.removeAllRanges();
        }
        if (!panned) return;
        box.scrollLeft = sl - dx;
        box.scrollTop = st - dy;
      });

      function done(e) {
        if (pid === null || (e && e.pointerId !== pid)) return;
        if (box.releasePointerCapture) {
          try { box.releasePointerCapture(pid); } catch (err) { /* already gone */ }
        }
        pid = null;
        box.classList.remove("panning");
        // A press on nothing, that went nowhere, means "put it all down".
        if (!panned && selection) clearSelection();
      }
      box.addEventListener("pointerup", done);
      box.addEventListener("pointercancel", done);
    }

    function renderGraph() {
      panel.innerHTML = "";
      data.forests.forEach(function (f) {
        var box = document.createElement("div");
        box.className = "gcanvas";
        if (!f.trees.length) {
          box.innerHTML = '<div class="empty">' + esc(T("empty.noCalls")) + "</div>";
          bindCanvas(box);   // empty canvas, but still somewhere to put things down
          panel.appendChild(seedBlock(f, box));
          return;
        }

        // Each TREE becomes its OWN number-subgraph: dedup is per-tree, so a
        // number shared by two unrelated trees stays two nodes and the trees
        // never fuse -- calls are joined in the graph only when they belong to
        // the same window-linked tree. pivotOf() is the party expanded one hop
        // further from the seed (depth = layer + 1); the call's other party
        // sits at depth = layer; each edge is a call, caller -> receiver.
        // Repeated calls between the same ordered pair are BUNDLED into a
        // single edge tagged with how many there were.
        //
        // Because edges here are CALLS and not parent-child links, this view
        // needs nothing extra for a call several parents reached: the call is
        // one edge between two numbers, which is what it was. also_links_to
        // matters only to the indented views, which can place it just once.
        function buildTree(t) {
          var nodes = Object.create(null), bmap = Object.create(null), bundles = [], seq = 0;
          var t0 = Infinity, t1 = -Infinity, calls = 0;
          function touch(number, ident, depth) {
            var rec = nodes[number];
            if (!rec) {
              rec = nodes[number] =
                { num: number, ident: ident || "", depth: depth, seq: seq++, "in": 0, out: 0 };
            } else {
              if (depth < rec.depth) rec.depth = depth;  // as close to the seed as any role puts it
              // identifications are per-call; keep the first one we are given
              if (!rec.ident && ident) rec.ident = ident;
            }
            return rec;
          }
          treeNodes(t).forEach(function (n) {
            touch(down ? n.caller : n.receiver, down ? n.caller_name : n.receiver_name, n.layer);
            touch(pivotOf(n, down), down ? n.receiver_name : n.caller_name, n.layer + 1);
            nodes[n.caller].out += 1;
            nodes[n.receiver]["in"] += 1;
            calls += 1;
            if (n.start < t0) t0 = n.start;
            if (n.end > t1) t1 = n.end;
            var key = n.caller + "," + n.receiver;   // bundle by ordered pair
            var bd = bmap[key];
            if (!bd) { bd = bmap[key] = { from: n.caller, to: n.receiver, calls: [] }; bundles.push(bd); }
            bd.calls.push(n);
          });

          bundles.forEach(function (bd) {
            bd.calls.sort(function (a, b) { return a.start - b.start; });
            bd.count = bd.calls.length;
            bd.t0 = bd.calls[0].start;
            bd.t1 = Math.max.apply(null, bd.calls.map(function (c) { return c.end; }));
            bd.talk = bd.calls.reduce(function (a, c) { return a + c.duration_sec; }, 0);
          });

          var cols = [], maxDepth = 0, rows = 1;
          Object.keys(nodes).forEach(function (k) {
            var r = nodes[k];
            (cols[r.depth] || (cols[r.depth] = [])).push(r);
            if (r.depth > maxDepth) maxDepth = r.depth;
          });
          cols.forEach(function (col) {
            if (!col) return;
            col.sort(function (a, b) { return a.seq - b.seq; });
            col.forEach(function (r, i) { r.row = i; });
            if (col.length > rows) rows = col.length;
          });
          return { nodes: nodes, bundles: bundles, maxDepth: maxDepth, rows: rows,
                   t0: t0, t1: t1, calls: calls };
        }

        // Stack the tree subgraphs vertically; each gets a caption strip above
        // it (how long that tree lasted) and a divider from the previous one.
        var CAP = 20, TGAP = 22;
        // Ranked, so the graph stacks its trees in the same order the indented
        // view lists them -- switching tabs must not reshuffle the page.
        var ranked = orderedTrees(f);
        var built = ranked.map(buildTree);
        var maxDepth = 0, yCursor = PAD;
        built.forEach(function (b) {
          if (b.maxDepth > maxDepth) maxDepth = b.maxDepth;
          b.capY = yCursor + 12;
          b.top = yCursor + CAP;
          b.bottom = b.top + (b.rows - 1) * DY + NODE_H;
          yCursor = b.bottom + TGAP;
        });
        var w = Math.max(PAD * 2 + NODE_W + maxDepth * DX, 320);
        var h = yCursor - TGAP + PAD;
        var s = svgEl("svg", {
          "class": "graph", width: w, height: h, viewBox: "0 0 " + w + " " + h,
          role: "img",
          // Coordinates below are computed, not laid out, so the SVG's own
          // text direction stays LTR and every mirror is explicit.
          direction: "ltr",
          "aria-label": T("graph.aria", { count: f.trees.length, seed: f.seed })
        });

        built.forEach(function (b, ti) {
          var treeKey = ranked[ti].__key;

          // The grid is where a number STARTS. bx/by is that; dx/dy is wherever
          // the reader has dragged it since, remembered per number per tree so
          // switching views or filtering does not undo the arranging.
          //
          // RTL mirrors the columns rather than the drawing: depth 0 (the seed)
          // starts at the right and the forest grows leftwards, so the diagram
          // reads outwards-from-the-seed the same way the text around it does.
          // Flipping the finished SVG with a transform would have mirrored the
          // labels and arrowheads too.
          Object.keys(b.nodes).forEach(function (k) {
            var r = b.nodes[k];
            r.bx = RTL
              ? w - PAD - NODE_W - r.depth * DX
              : PAD + r.depth * DX;
            r.by = b.top + r.row * DY;
            var at = moved[treeKey + "|" + r.num];
            r.dx = at ? at.dx : 0;
            r.dy = at ? at.dy : 0;
          });
          function NX(r) { return r.bx + r.dx; }           // box left edge
          function NY(r) { return r.by + r.dy; }           // box top edge
          function CY(r) { return NY(r) + NODE_H / 2; }    // box mid-height

          if (ti > 0) {
            var dvy = b.top - CAP - TGAP / 2;
            s.appendChild(svgEl("line", { "class": "gdivide", x1: PAD, y1: dvy, x2: w - PAD, y2: dvy }));
          }

          // per-tree caption: WHEN this tree started and how long it took.
          // It sits above the tree's first column, which RTL has moved. This
          // one is translated text, so it always reads the way the page does.
          var cap = svgEl("text", {
            "class": "gcap", y: b.capY,
            x: RTL ? w - PAD : PAD,
            "text-anchor": anchorFor(RTL),
            direction: RTL ? "rtl" : "ltr"
          });
          var roots = ranked[ti].root_count;
          cap.textContent = T("graph.cap", {
            index: ranked[ti].__index, day: day(b.t0),
            time: clock(b.t0).slice(0, 5),
            span: dur(b.t1 - b.t0), calls: b.calls
          }) + (roots > 1 ? T("graph.capRoots", { roots: roots }) : "");
          // The score rides on the caption in its own colour. The graph is the
          // default tab, so without this the ranking is visible in the ORDER
          // but nowhere in the picture -- and a reader who has not noticed the
          // order has nothing to read. A tspan because SVG text takes no
          // child element that can carry its own fill, and repainting the
          // whole caption would drown the rest of it.
          appendScoreTspan(cap, ranked[ti]);
          var capTitle = svgEl("title");
          capTitle.textContent = T("graph.cap.t", {
            from: day(b.t0) + " " + clock(b.t0),
            to: day(b.t1) + " " + clock(b.t1),
            calls: b.calls, pairs: b.bundles.length
          }) + (roots > 1 ? T("graph.cap.tRoots", { roots: roots }) : "");
          cap.appendChild(capTitle);
          s.appendChild(cap);

          // edges, one per bundle; opposite-direction bundles between the same
          // two nodes get offset so they don't overlap. Each keeps a layout()
          // closure so a dragged node can redraw only the edges it touches.
          var pairLanes = Object.create(null), edgesOf = Object.create(null);
          function pkey(bd) {
            return bd.from < bd.to ? bd.from + "," + bd.to : bd.to + "," + bd.from;
          }
          b.bundles.forEach(function (bd) { (pairLanes[pkey(bd)] || (pairLanes[pkey(bd)] = [])).push(bd); });
          b.bundles.forEach(function (bd) {
            var a = b.nodes[bd.from], bb = b.nodes[bd.to];
            var lane = pairLanes[pkey(bd)];
            var off = (lane.indexOf(bd) - (lane.length - 1) / 2) * 11;

            var rep = bd.calls[0];
            var g = svgEl("g", {
              "class": "gedge" + (bd.count > 1 ? " multi" : ""),
              "data-vid": rep.__vid,
              // every call this edge stands for, so highlighting a pair or a
              // track lights the bundle when ANY of them is in it
              "data-vids": bd.calls.map(function (c) { return c.__vid; }).join(","),
              "data-text": bd.calls.map(textKey).join(" ")
            });
            // The route itself, in the colour of what it scored. A bundle
            // folds its calls the way a tree folds its own.
            if (SCORES) {
              var edgeScore = bundleScore(bd.calls);
              if (edgeScore === null) {
                g.classList.add("unscored");
              } else {
                g.classList.add("scored");
                g.style.setProperty("--ec", scoreColor(edgeScore).bg);
              }
            }
            var hit = svgEl("path", { "class": "ehit" });   // fat invisible hit target
            var line = svgEl("path", { "class": "edge" });
            var head = svgEl("path", { "class": "ehead" });
            g.appendChild(hit);
            g.appendChild(line);
            g.appendChild(head);

            // label: the relay gap to the parent call (how long after the child
            // ended the parent began; negative = they overlapped), plus x N when
            // several calls are bundled.
            var parts = [];
            var pnode = parentOf[rep.__vid];
            bd.relayGap = pnode ? gapOf(pnode, rep, down) : null;
            if (bd.relayGap != null) {
              parts.push(bd.relayGap < 0 ? "−" + dur(-bd.relayGap) : "+" + dur(bd.relayGap));
            }
            if (bd.count > 1) parts.push("×" + bd.count);
            var badge = null;
            if (parts.length) {
              badge = svgEl("text", { "class": "ecount", "text-anchor": "middle" });
              badge.textContent = parts.join("  ");
              g.appendChild(badge);
            }

            var rec = {};
            rec.layout = function () {
              var acx = NX(a) + NODE_W / 2, bcx = NX(bb) + NODE_W / 2;
              var x1, x2, y1 = CY(a) + off, y2 = CY(bb) + off, dir, same = false;
              if (bcx > acx) { x1 = NX(a) + NODE_W; x2 = NX(bb); dir = 1; }        // receiver right
              else if (bcx < acx) { x1 = NX(a); x2 = NX(bb) + NODE_W; dir = -1; }  // receiver left
              else { x1 = NX(a) + NODE_W; x2 = NX(bb) + NODE_W; dir = -1; same = true; }  // stacked

              var mx = (x1 + x2) / 2, my = (y1 + y2) / 2, d;
              if (same) {
                d = "M" + x1 + "," + y1 + "C" + (x1 + 46) + "," + y1 + " " +
                    (x2 + 46) + "," + y2 + " " + x2 + "," + y2;
                mx = Math.max(x1, x2) + 26;
              } else {
                d = "M" + x1 + "," + y1 + "C" + mx + "," + y1 + " " + mx + "," + y2 + " " + x2 + "," + y2;
              }
              hit.setAttribute("d", d);
              line.setAttribute("d", d);
              var hx = x2 - 7 * dir;                       // arrowhead: true call direction
              head.setAttribute("d",
                "M" + x2 + "," + y2 + "L" + hx + "," + (y2 - 3.6) + "L" + hx + "," + (y2 + 3.6) + "Z");
              if (badge) {
                badge.setAttribute("x", mx);
                badge.setAttribute("y", my - 4);
              }
            };
            rec.layout();
            (edgesOf[bd.from] || (edgesOf[bd.from] = [])).push(rec);
            if (bd.to !== bd.from) (edgesOf[bd.to] || (edgesOf[bd.to] = [])).push(rec);

            bindEdgeTip(g, bd);
            bindPick(g, rep);
            s.appendChild(g);
          });

          function relayout(r) {
            (edgesOf[r.num] || []).forEach(function (rec) { rec.layout(); });
          }

          // number / person nodes. Drawn after the edges so they sit on top --
          // which is also what makes them the thing you grab.
          Object.keys(b.nodes).forEach(function (k) {
            var r = b.nodes[k], x = r.bx, y = r.by;
            var g = svgEl("g", {
              "class": "gnode", "data-node": r.num, "data-tree": treeKey,
              "data-text": (r.num + " " + r.ident).toLowerCase()
            });
            // Shapes stay at the grid position; dragging moves the whole group,
            // so nothing has to be re-measured to redraw it.
            if (r.dx || r.dy) {
              g.setAttribute("transform", "translate(" + r.dx + "," + r.dy + ")");
            }
            g.appendChild(svgEl("rect", { "class": "gbox", x: x, y: y, width: NODE_W, height: NODE_H }));
            // Inside the box, the dot leads and the text follows it -- which
            // means the right-hand edge when the page reads right to left.
            var dotX = RTL ? x + NODE_W - 13 : x + 13;
            var textX = RTL ? x + NODE_W - 24 : x + 24;
            g.appendChild(svgEl("circle", {
              "class": "gdot " + layClass(r.depth), cx: dotX, cy: y + NODE_H / 2, r: 4.5
            }));
            // The identification leads and the number rides below it. With no
            // identification the number is the only line, so it takes the lead
            // style and centres rather than sitting where a second line would.
            //
            // Both hang off textX, but they ask for it differently, because
            // text-anchor is resolved in the TEXT's own direction and these two
            // do not share one: the number is pinned LTR (digits and a "+"),
            // while an identification is prose and follows the page. For the
            // identification "start" IS the leading edge in either direction;
            // for the number, reaching a right-hand edge is spelled "end".
            //
            // Getting this wrong does not nudge a label -- it anchors it by the
            // far edge and runs it back out of the box.
            if (r.ident) {
              // The identification reads in ITS OWN direction, not the page's
              // -- see isRtlText. anchorFor turns that back into the right edge.
              var identRtl = isRtlText(r.ident);
              var lead = svgEl("text", {
                "class": "glabel", x: textX, y: y + 12,
                "text-anchor": anchorFor(identRtl),
                direction: identRtl ? "rtl" : "ltr"
              });
              lead.textContent = shortIdent(r.ident);   // the node tip has it in full
              g.appendChild(lead);
            }
            var num = svgEl("text", {
              "class": r.ident ? "gsub" : "glabel", x: textX,
              y: y + (r.ident ? 24 : 20), "text-anchor": anchorFor(false)
            });
            num.textContent = r.num;
            g.appendChild(num);
            bindNodeTip(g, r);
            bindDrag(g, r, s, w, h, treeKey, relayout);   // selection lives there too
            s.appendChild(g);
          });
        });

        box.appendChild(s);
        bindCanvas(box);
        panel.appendChild(seedBlock(f, box));
      });
    }

    function renderTimeline() {
      panel.innerHTML = "";
      data.forests.forEach(function (f) {
        var box = document.createElement("div");
        box.className = "tl";
        // Identifications make the label column carry roughly twice the text,
        // so give it room -- but only when there are any to show.
        box.style.setProperty("--lw", hasIdents ? "330px" : "270px");
        if (!f.trees.length) {
          box.innerHTML = '<div class="empty">' + esc(T("empty.noCalls")) + "</div>";
          panel.appendChild(seedBlock(f, box));
          return;
        }
        var axis = document.createElement("div"); axis.className = "axis";
        var rows = document.createElement("div"); rows.className = "rows";
        var grid = document.createElement("div"); grid.className = "gridlines";
        // Time runs the way the page reads: earliest at the start of the line.
        // These are percentages in a style attribute, which no logical property
        // can reach, so the edge they are measured from is chosen here.
        var edge = startEdge();
        for (var i = 0; i <= 5; i++) {
          var p = i / 5;
          var tk = document.createElement("div");
          tk.className = "tick"; tk.style[edge] = p * 100 + "%";
          tk.textContent = clock(t0 + p * span);
          axis.appendChild(tk);
          var gl = document.createElement("div");
          gl.className = "gl"; gl.style[edge] = p * 100 + "%";
          grid.appendChild(gl);
        }
        rows.appendChild(grid);
        orderedTrees(f).forEach(function (t) {
          treeNodes(t).forEach(function (n) {
            var row = document.createElement("div");
            row.className = "trow";
            row.dataset.text = textKey(n);
            row.dataset.vid = n.__vid;
            var label = document.createElement("div");
            label.className = "tlabel";
            label.style.paddingInlineStart = n.layer * 12 + "px";
            label.innerHTML = pairHtml(n.caller, n.caller_name,
                                       n.receiver, n.receiver_name);
            var track = document.createElement("div");
            track.className = "track";
            var bar = document.createElement("div");
            bar.className = "tbar " + layClass(n.layer);
            // The bar IS the call, so where there is a score it takes it. The
            // layer class stays on for the unscored case and as the fallback.
            var rowPaint = paintByScore(row, n.call_id);
            if (rowPaint) bar.style.background = rowPaint.bg;
            bar.style[edge] = ((n.start - t0) / span) * 100 + "%";
            bar.style.width = Math.max(((n.end - n.start) / span) * 100, 0.4) + "%";
            track.appendChild(bar);
            row.appendChild(label); row.appendChild(track);
            bindTip(row, n);
            bindPick(row, n);
            rows.appendChild(row);
          });
        });
        box.appendChild(axis); box.appendChild(rows);
        panel.appendChild(seedBlock(f, box));
      });
    }

    /* A party in a table cell: the two lines stacked rather than run together,
     * because a column is narrow and the rows have to stay scannable. */
    function partyCell(number, ident) {
      return ident
        ? identHtml(ident) + '<div class="sub num">' + numberHtml(number) + "</div>"
        : '<span class="num">' + numberHtml(number) + "</span>";
    }

    /* The call's OWN score, which is what the service actually returned -- the
     * tree numbers above are folded from these. Rows the service had no
     * opinion about show a dash rather than a zero. The column only exists on
     * a build that has scores, so the table is unchanged without them. */
    function callScoreCell(n) {
      if (!SCORES) return "";
      var value = (SCORES.calls || {})[n.call_id];
      if (value === undefined || value === null) return '<td class="n">—</td>';
      var paint = scoreColor(value);
      return '<td class="n"><span class="tscore" style="background:' + paint.bg +
        ";color:" + paint.fg + '">' + esc(String(Math.round(value * 10) / 10)) +
        "</span></td>";
    }

    function renderTable() {
      var rows = flat.map(function (n) {
        var parent = parentOf[n.__vid];
        var gap = parent ? gapOf(parent, n, down) : null;
        return '<tr data-text="' + textKey(n) + '" data-vid="' + n.__vid + '">' +
          '<td><span class="sw ' + layClass(n.layer) + '"></span> ' + n.layer + "</td>" +
          "<td>" + partyCell(n.caller, n.caller_name) + "</td>" +
          "<td>" + partyCell(n.receiver, n.receiver_name) + "</td>" +
          '<td class="n"><bdi dir="ltr">' + day(n.start) + " " + clock(n.start) + "</bdi></td>" +
          '<td class="n">' + clock(n.end) + "</td>" +
          '<td class="n">' + dur(n.duration_sec) + "</td>" +
          '<td class="n">' + (gap === null ? "—"
            : '<span class="gap' + (gap < 0 ? " ov" : "") + '">' + gapText(gap) + "</span>") + "</td>" +
          '<td class="n">' + (n.repeat_count > 1
            ? '<span class="rep">×' + n.repeat_index + "/" + n.repeat_count + "</span>"
            : "—") + "</td>" +
          '<td class="n"><bdi dir="ltr">' + esc(n.call_id) + "</bdi></td>" +
          callScoreCell(n) + "</tr>";
      }).join("");
      panel.innerHTML = "<table><thead><tr>" +
        "<th>" + esc(T("th.layer")) + "</th>" +
        "<th>" + esc(T("th.caller")) + "</th>" +
        "<th>" + esc(T("th.receiver")) + "</th>" +
        "<th>" + esc(T("th.start")) + "</th>" +
        "<th>" + esc(T("th.end")) + "</th>" +
        "<th>" + esc(T("th.duration")) + "</th>" +
        '<th title="' + esc(T("th.gap.t")) + '">' + esc(T("th.gap")) + "</th>" +
        '<th title="' + esc(T("th.repeat.t")) + '">' + esc(T("th.repeat")) + "</th>" +
        "<th>" + esc(T("th.callId")) + "</th>" +
        (SCORES ? "<th>" + esc(T("th.score")) + "</th>" : "") +
        "</tr></thead><tbody>" + rows + "</tbody></table>";
      panel.querySelectorAll("tbody tr").forEach(function (tr) {
        var n = flat[Number(tr.dataset.vid)];
        bindTip(tr, n);
        bindPick(tr, n);
      });
    }

    var view = "graph";
    var renderers = {
      graph: renderGraph, tree: renderTree, timeline: renderTimeline, table: renderTable
    };

    function applyFilter() {
      var q = $(".q").value.trim().toLowerCase();
      root.querySelectorAll("[data-text]").forEach(function (el) {
        var hit = q && el.dataset.text.indexOf(q) !== -1;
        el.classList.toggle("hit", !!hit);
        el.classList.toggle("dim", !!q && !hit);
        if (hit) { // reveal collapsed ancestors so a match is never hidden
          var p = el.closest("li");
          while (p) {
            p.classList.remove("collapsed");
            p = p.parentElement ? p.parentElement.closest("li") : null;
          }
        }
      });
    }

    function setAll(collapsed) {
      root.querySelectorAll(".tree li").forEach(function (li) {
        if (!li.querySelector("ul")) return;
        li.classList.toggle("collapsed", collapsed);
        var b = li.querySelector(".tw");
        if (b) { b.textContent = collapsed ? "+" : "−"; b.setAttribute("aria-expanded", String(!collapsed)); }
      });
    }

    function render() {
      renderers[view]();
      applyFilter();
      applyHighlight();   // a selection survives switching views
      $(".x-expand").hidden = view !== "tree";
      $(".x-collapse").hidden = view !== "tree";
      $(".x-reset").hidden = view !== "graph" || !Object.keys(moved).length;
    }

    /* Enlarge: whichever view is showing, filling the screen.
     *
     * A forest is wide and these views are cramped in a panel on a page. Real
     * fullscreen where the browser grants it (the web UI's iframe is allowed
     * it); a fixed overlay where it does not, which is the same thing minus
     * the browser chrome and always available -- so the button never does
     * nothing. Either way Esc comes back. */
    var big = false;

    function nativeFull() {
      return document.fullscreenElement || document.webkitFullscreenElement || null;
    }

    /* The tooltip lives on <body>, which is the wrong place in either big mode
     * and for two different reasons: native fullscreen paints ONLY the
     * fullscreen element's subtree, so a sibling tooltip is never drawn, and
     * the overlay fallback sits at z-index 100 against the tooltip's 50, so it
     * covers it. Both end the same way -- you hover a call in big mode and
     * nothing appears. Parenting it into `root` while big fixes both at once:
     * inside the fullscreen subtree, and inside the overlay's stacking
     * context rather than under it. `position:fixed` still measures against
     * the viewport because nothing on the way up sets a transform, filter or
     * perspective, which are the only things that would make it measure
     * against an ancestor instead. */
    function homeTip(on) {
      var host = on ? root : document.body;
      if (tipEl.parentNode !== host) host.appendChild(tipEl);
    }

    function setBig(on, native) {
      big = on;
      homeTip(on);
      hideTip();          // a tip mid-fade would otherwise reappear detached
      root.classList.toggle("big", on);
      root.classList.toggle("overlay", on && !native);  // fullscreen already fills
      var b = $(".x-big");
      b.innerHTML = on ? ICON_SHRINK : ICON_ENLARGE;
      b.setAttribute("aria-label", T(on ? "btn.shrink" : "btn.enlarge"));
      b.setAttribute("title", T(on ? "btn.shrink.t" : "btn.enlarge.t"));
      b.setAttribute("aria-pressed", String(on));
    }

    function toggleBig() {
      if (big) {
        var exit = document.exitFullscreen || document.webkitExitFullscreen;
        if (nativeFull() && exit) { try { exit.call(document); } catch (e) { /* ignore */ } }
        setBig(false, false);
        return;
      }
      // Enlarge NOW and ask for the screen at the same time, rather than
      // waiting on the request to settle -- a button that does nothing for a
      // moment reads as a button that did nothing.
      setBig(true, true);
      var fallback = function () { if (big) setBig(true, false); };
      var ask = root.requestFullscreen || root.webkitRequestFullscreen;
      if (!ask) { fallback(); return; }
      try {
        var going = ask.call(root);
        if (going && going.catch) going.catch(fallback);   // sandboxed, or refused
        // Older fire-and-forget implementations report neither way.
        setTimeout(function () { if (big && !nativeFull()) fallback(); }, 250);
      } catch (e) {
        fallback();
      }
    }

    root.querySelectorAll(".tabs button").forEach(function (b) {
      b.addEventListener("click", function () {
        root.querySelectorAll(".tabs button").forEach(function (x) {
          x.setAttribute("aria-selected", String(x === b));
        });
        view = b.dataset.view;
        hideTip();
        render();
      });
    });
    $(".q").addEventListener("input", applyFilter);
    $(".x-expand").addEventListener("click", function () { setAll(false); });
    $(".x-collapse").addEventListener("click", function () { setAll(true); });
    $(".x-reset").addEventListener("click", function () {
      Object.keys(moved).forEach(function (k) { delete moved[k]; });
      render();
    });
    $(".x-big").addEventListener("click", toggleBig);
    // Leaving fullscreen by Esc or the browser's own control must not leave the
    // button saying "Exit".
    ["fullscreenchange", "webkitfullscreenchange"].forEach(function (name) {
      document.addEventListener(name, function () {
        if (big && !nativeFull()) setBig(false, false);
      });
    });
    // The overlay fallback has no browser chrome to escape from, so give it Esc.
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && big && !nativeFull()) setBig(false, false);
    });

    render();
  };
})();
