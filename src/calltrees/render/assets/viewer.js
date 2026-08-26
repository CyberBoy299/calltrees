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
    /* Categorical slots 1 and 2, for the one analysis chart whose series ARE
       the subject (placed vs received). Validated as a pair in both modes:
       adjacent CVD dE 24.7 light / 26.8 dark, normal-vision 33.6 / 31.8, both
       above 3:1 on their surface. Everything else here is one hue, because a
       second colour that is not carrying identity is noise. */
    --series-1:#2a78d6; --series-2:#eb6834;
    /* Chat chrome, not data: the bubbles carry no value, so these are picked
       for recognisability and text contrast rather than run through the
       palette's series checks. Ink on both bubbles clears 4.5:1. */
    --chat-ground:#f2f1ed; --chat-them:#fcfcfb; --chat-me:#d9f2d0;
    --chat-name:#52514e;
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
      /* The same two hues, stepped for the dark surface -- not an automatic
         flip of the light values. */
      --series-1:#3987e5; --series-2:#d95926;
      --chat-ground:#111110; --chat-them:#232322; --chat-me:#1f4034;
      --chat-name:#c3c2b7;
    }
  }
  :root[data-theme="dark"] .viz-root {
    color-scheme: dark;
    --surface-1:#1a1a19; --plane:#0d0d0d;
    --text-primary:#ffffff; --text-secondary:#c3c2b7; --muted:#898781;
    --grid:#2c2c2a; --baseline:#383835; --border:rgba(255,255,255,0.10);
    --hit:rgba(57,135,229,0.20);
    --L0:#b7d3f6; --L1:#86b6ef; --L2:#5598e7; --L3:#2a78d6; --L4:#1c5cab;
    --series-1:#3987e5; --series-2:#d95926;
    --chat-ground:#111110; --chat-them:#232322; --chat-me:#1f4034;
    --chat-name:#c3c2b7;
  }

  .viz-root .sub { color:var(--text-secondary); font-size:13px; margin-bottom:14px; }
  .viz-root .chips { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px; }
  .viz-root .chip { font-size:12px; color:var(--text-secondary); background:var(--surface-1);
    border:1px solid var(--border); border-radius:999px; padding:3px 10px; }
  .viz-root .chip b { color:var(--text-primary); font-weight:600; }

  .viz-root .stats { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px; }
  .viz-root .stat { background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; padding:9px 14px; min-width:96px; }
  .viz-root .stat .v { font-size:21px; font-weight:600; letter-spacing:-0.02em; }
  .viz-root .stat .k { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.05em; }

  /* The toolbar follows you down a long forest: sticky to the top of whatever
   * is scrolling (the page standalone, the iframe in the web UI). Opaque and
   * gutter-bleeding so rows pass underneath rather than through it. */
  .viz-root .bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center;
    position:sticky; top:0; z-index:30; background:var(--plane);
    margin:0 -12px 10px; padding:9px 12px; border-bottom:1px solid var(--border); }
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

  /* -- the grade filter, a band under the toolbar ------------------------
   * Its own row rather than another control in the bar: it is a statement
   * about what the page is showing, so it belongs where the reader can see it
   * standing while they read, next to the count of what it left. */
  .viz-root .gradebar { display:flex; align-items:center; gap:8px; flex-wrap:wrap;
    margin-bottom:10px; font-size:12px; color:var(--text-secondary); }
  .viz-root .gradebar .glab { font-weight:600; color:var(--text-primary); }
  .viz-root .gradebar select, .viz-root .gradebar input[type="number"] {
    font:inherit; font-size:12px; padding:5px 8px; border:1px solid var(--border);
    border-radius:8px; background:var(--surface-1); color:var(--text-primary); }
  .viz-root .gradebar input[type="number"] { width:72px;
    font-variant-numeric:tabular-nums; }
  .viz-root .gradebar .gdash { color:var(--muted); }
  .viz-root .gradebar .gunsc { display:flex; align-items:center; gap:5px;
    cursor:pointer; }
  .viz-root .gradebar .gcount { color:var(--muted); min-width:0; }
  /* A filter that has hidden everything looks exactly like a build that found
   * nothing. This line is the only thing on screen that tells them apart, so
   * when it is the whole answer it stops being a quiet aside. */
  .viz-root .gradebar .gcount.empty-hit { color:var(--text-primary);
    font-weight:600; }

  /* Filtered out, but still drawn: see applyGradeMarks. Faded rather than
   * removed, and never so faint that it cannot be read or clicked -- it is
   * still part of the chain, which is the whole reason it is still here. */
  .viz-root .gout { opacity:.28; }
  .viz-root .gout:hover { opacity:.7; }

  /* The transcript's language switch: the same segmented shape as the view
   * tabs, so a reader who has used one has used the other. */
  .viz-root .langs2 { display:inline-flex; gap:2px; margin-bottom:8px;
    padding:2px; background:var(--surface-1); border:1px solid var(--border);
    border-radius:8px; }
  .viz-root .langs2 button { font:inherit; font-size:11.5px; border:0;
    background:transparent; color:var(--text-secondary); cursor:pointer;
    padding:3px 10px; border-radius:6px; }
  .viz-root .langs2 button[aria-pressed="true"] { background:var(--plane);
    color:var(--text-primary); font-weight:600; }

  .viz-root .legend { display:flex; align-items:center; gap:14px; flex-wrap:wrap;
    margin-bottom:12px; font-size:12px; color:var(--text-secondary); }
  .viz-root .legend .items { display:flex; gap:12px; flex-wrap:wrap; }
  .viz-root .legend .item { display:flex; align-items:center; gap:5px; }

  .viz-root .sw { width:10px; height:10px; border-radius:3px; flex:none; display:inline-block; }
  .viz-root .lay-0{background:var(--L0)} .viz-root .lay-1{background:var(--L1)}
  .viz-root .lay-2{background:var(--L2)} .viz-root .lay-3{background:var(--L3)}
  .viz-root .lay-4{background:var(--L4)}

  /* 12, not 16: the panel is a frame around a drawing that pans, so its
   * padding is width and height the drawing does not get. */
  /* [hidden] is a display rule, and every class in this stylesheet that sets
   * a display outranks it -- which is how the amber "still building" banner
   * and the focus chip, both marked hidden on a finished forest, were still
   * drawn as two empty bars above the picture. One rule at the root, so
   * hidden means hidden here whatever else an element is. */
  .viz-root [hidden] { display:none !important; }

  .viz-root .panel { background:var(--surface-1); border:1px solid var(--border);
    border-radius:12px; padding:12px; overflow-x:auto; }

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
  .viz-root .profile { display:flex; align-items:flex-end; gap:3px; margin-bottom:10px;
    padding:8px 12px; background:var(--surface-1); border:1px solid var(--border);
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
  /* The tallest thing on the page, deliberately: it is a drawing you pan, so
   * every row of it that fits is a drag nobody has to make. The cap only
   * stops it running past the window on a forest that is taller still. */
  .viz-root .gcanvas { position:relative; overflow:auto; overscroll-behavior:contain;
    max-height:min(82vh, 1400px); cursor:grab; touch-action:none; }
  /* Belt and braces against a pan turning into a text selection: the press is
   * cancelled in JS, and while the pan runs nothing in here is selectable at
   * all. Only while it runs -- a number in the graph stays copyable when you
   * are not dragging. */
  .viz-root .gcanvas.panning { cursor:grabbing;
    -webkit-user-select:none; user-select:none; }
  .viz-root .big .gcanvas { max-height:calc(100vh - 210px); }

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

  /* -- the same node, as a card you could hand somebody ------------------
   * A second graph view at a size that shows a person rather than a shape:
   * the face big enough to recognise, the name at a size nobody leans in for,
   * the role under it, the tags, and how much they talked. Same layout, same
   * edges, same drag -- only the node is bigger. */
  .viz-root .graph .gticket { rx:12; ry:12; }
  .viz-root .graph .gname { font-size:14px; font-weight:600;
    fill:var(--text-primary); }
  .viz-root .graph .grole { font-size:11px; fill:var(--text-secondary); }
  .viz-root .graph .gcount { font-size:10px; fill:var(--muted);
    font-variant-numeric:tabular-nums; }
  .viz-root .graph .ginit { font-size:19px; font-weight:600; fill:#fff;
    letter-spacing:.02em; }
  .viz-root .graph .gtag { rx:7; ry:7; fill:var(--plane); stroke:var(--border);
    stroke-width:1px; }
  .viz-root .graph .gtagt { font-size:9.5px; fill:var(--text-secondary); }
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

  /* -- still building --------------------------------------------------
   * A forest published layer by layer is a real forest and an unfinished
   * one, and the second half of that sentence has to be as loud as the
   * first: everything below this bar may still gain calls, so it must not
   * be read as a finding. Amber, the same status colour truncation uses,
   * and it disappears the moment the build lands. */
  .viz-root .building { display:flex; align-items:center; gap:10px;
    background:var(--surface-1); border:1px solid var(--border);
    border-inline-start:4px solid #fab219; border-radius:10px;
    padding:9px 13px; margin-bottom:12px; font-size:12.5px;
    color:var(--text-secondary); }
  .viz-root .building b { color:var(--text-primary); }
  /* A pulse rather than a spinner: it says "alive" without asking to be
   * watched, and it costs no layout. */
  .viz-root .pulse { width:9px; height:9px; border-radius:50%; flex:none;
    background:#fab219; animation:viz-pulse 1.4s ease-in-out infinite; }
  @keyframes viz-pulse { 0%,100% { opacity:1; } 50% { opacity:.25; } }
  @media (prefers-reduced-motion: reduce) { .viz-root .pulse { animation:none; } }

  /* -- the inspector: details you can read without holding the pointer --
   * Every tooltip in here vanishes the moment you look away from it, which
   * makes reading two calls a matter of aiming twice and remembering the
   * first. The inspector is the same information, PINNED: click a call, a
   * number or a tree and it stays until you pick another. The tooltips are
   * still there for the glance; this is for the reading. */
  .viz-root .work { display:flex; gap:14px; align-items:flex-start; }
  .viz-root .work > .panel { flex:1 1 auto; min-width:0; }
  /* Beside the views, and STILL beside them when the page is not enlarged.
   * This panel is read against what is on screen -- you click a call in the
   * graph and read who it was, then click the next one -- so a details block
   * stacked above the views is a details block you scroll away from to use
   * the thing it describes. It therefore stays a column down to a width that
   * genuinely cannot hold two (a phone), narrowing rather than jumping: a
   * quarter of the width, up to 520px on a wide screen, no less than 248px,
   * which still fits a
   * card, a score and a line of transcript. The basis is a proportion rather
   * than a fixed 322px because the page is no longer capped at a reading
   * column: on a wide screen the room the views do not need is room this
   * panel can use, and it is the one thing here that holds prose.
   *
   * And it is sticky, so it does not merely start beside the views but stays
   * there: a forest is taller than any window, and a panel that scrolled off
   * with the first tree would be gone exactly when the reader reached the
   * calls they were curious about. Its offset clears the toolbar, which is sticky
   * at 0 and paints over this one (z-index 30 against 5). */
  .viz-root .insp { flex:0 1 clamp(248px, 27%, 520px); min-width:248px;
    align-self:flex-start;
    position:sticky; top:58px; z-index:5;
    background:var(--surface-1); border:1px solid var(--border);
    border-radius:12px; padding:0; overflow:hidden;
    display:flex; flex-direction:column; max-height:calc(100vh - 78px); }
  .viz-root.big .insp { top:62px; max-height:calc(100vh - 82px); }
  /* Narrower than this there is no second column to be, so it becomes a block
   * above the views rather than squeezing both into nothing. */
  @media (max-width: 720px) {
    .viz-root .work { flex-direction:column; }
    .viz-root .insp { flex:none; width:100%; position:static;
      min-width:0; max-height:none; }
  }
  .viz-root .insp-h { display:flex; align-items:center; gap:8px;
    padding:9px 13px; border-bottom:1px solid var(--grid);
    font-size:11px; text-transform:uppercase; letter-spacing:.05em;
    color:var(--muted); flex:none; }
  .viz-root .insp-h .kind { color:var(--text-primary); font-weight:600; }
  .viz-root .insp-b { padding:13px; overflow-y:auto; flex:1 1 auto; }
  .viz-root .insp.hidden { display:none; }
  .viz-root .insp-idle { color:var(--muted); font-size:12.5px; }
  .viz-root .insp section { margin-bottom:14px; }
  .viz-root .insp section:last-child { margin-bottom:0; }
  .viz-root .insp h4 { font-size:10.5px; text-transform:uppercase;
    letter-spacing:.05em; color:var(--muted); margin:0 0 6px; font-weight:600; }
  .viz-root .insp .r { display:flex; justify-content:space-between; gap:12px;
    align-items:baseline; padding:2px 0; font-size:12.5px; }
  .viz-root .insp .r > span:first-child { color:var(--muted); flex:none; }
  .viz-root .insp .r > span:last-child { text-align:end; min-width:0;
    overflow-wrap:anywhere; font-variant-numeric:tabular-nums; }

  /* -- the identity ticket ----------------------------------------------
   * A number is eleven digits nobody recognises. A card is a face, a name,
   * a line of context and whatever else the directory chose to send -- and
   * the fields are drawn from the data, not from a list here, so a service
   * that starts sending one more shows one more. */
  .viz-root .ticket { display:flex; gap:11px; align-items:flex-start;
    padding:11px; border:1px solid var(--border); border-radius:10px;
    background:var(--plane); }
  .viz-root .ticket .face { width:46px; height:46px; border-radius:10px;
    flex:none; object-fit:cover; background:var(--surface-1);
    border:1px solid var(--border); }
  /* No photo is not a hole: initials on the layer ramp, so a card without a
   * picture is still a card and not a gap where one should be. */
  .viz-root .ticket .initials { display:flex; align-items:center;
    justify-content:center; font-size:16px; font-weight:600; color:#fff;
    letter-spacing:.02em; }
  .viz-root .ticket .who { min-width:0; flex:1 1 auto; }
  .viz-root .ticket .nm { font-weight:600; font-size:14px;
    overflow-wrap:anywhere; }
  .viz-root .ticket .st { color:var(--text-secondary); font-size:12px;
    margin-top:1px; overflow-wrap:anywhere; }
  .viz-root .ticket .no { color:var(--muted); font-size:12px; margin-top:3px;
    font-variant-numeric:tabular-nums; }
  .viz-root .tags { display:flex; flex-wrap:wrap; gap:5px; margin-top:7px; }
  .viz-root .tag { font-size:10.5px; color:var(--text-secondary);
    background:var(--surface-1); border:1px solid var(--border);
    border-radius:999px; padding:1px 8px; }
  .viz-root .ticket-note { font-size:12px; color:var(--text-secondary);
    margin-top:8px; padding-top:8px; border-top:1px solid var(--grid); }
  .viz-root .nocard { color:var(--muted); font-size:12px; }

  /* -- why a score is what it is ---------------------------------------
   * The fold is arithmetic this tool performed, so it can always be shown:
   * the rule, and the calls it ran over, clickable. Anything the service
   * said on top of that sits under it, marked as the service's words. */
  .viz-root .why { font-size:12.5px; color:var(--text-secondary);
    line-height:1.45; }
  .viz-root .reasons { margin-top:8px; }
  .viz-root .reason { display:flex; gap:8px; align-items:baseline;
    padding:3px 0; border-top:1px solid var(--grid); font-size:12.5px; }
  .viz-root .reason:first-child { border-top:0; }
  .viz-root .reason .rl { color:var(--text-primary); flex:1 1 auto;
    min-width:0; overflow-wrap:anywhere; }
  .viz-root .reason .rv { color:var(--text-secondary); flex:none;
    font-variant-numeric:tabular-nums; }
  .viz-root .reason .rw { flex:none; font-size:10.5px; font-weight:600;
    color:var(--text-secondary); background:var(--plane);
    border:1px solid var(--border); border-radius:999px; padding:0 6px; }
  /* -- the logics applied to a call --------------------------------------
   * A row per named rule: what it is called, what it scored, and a bar on the
   * SAME scale as every other score on the page, so "40" here means what "40"
   * means anywhere else. A logic with no number of its own gets the word
   * "fired" rather than an empty bar -- an empty bar would read as zero, and
   * zero is a judgement nobody made. */
  .viz-root .logics { display:flex; flex-direction:column; gap:9px; }
  .viz-root .logic { min-width:0; }
  .viz-root .lgh { display:flex; align-items:baseline; gap:8px; }
  .viz-root .lgn { flex:1 1 auto; min-width:0; font-size:12.5px;
    overflow-wrap:anywhere; }
  .viz-root .lgv { flex:none; font-size:12px; font-weight:600;
    font-variant-numeric:tabular-nums; color:var(--text-secondary); }
  .viz-root .lgflag { flex:none; font-size:10px; font-weight:600;
    color:var(--text-secondary); background:var(--plane);
    border:1px solid var(--border); border-radius:999px; padding:0 7px; }
  .viz-root .lgbar { height:6px; border-radius:3px; background:var(--grid);
    margin-top:4px; overflow:hidden; }
  .viz-root .lgbar span { display:block; height:100%; border-radius:3px;
    min-width:2px; }
  .viz-root .lgf { display:flex; flex-wrap:wrap; gap:4px 10px; margin-top:4px;
    font-size:10.5px; color:var(--muted); }

  .viz-root .contribs { display:flex; flex-direction:column; gap:2px; }
  .viz-root .contrib { display:flex; align-items:center; gap:7px; width:100%;
    font:inherit; font-size:12px; text-align:start; cursor:pointer;
    background:transparent; border:0; border-radius:6px; padding:3px 5px;
    color:var(--text-primary); }
  .viz-root .contrib:hover { background:var(--hit); }
  .viz-root .contrib .dot { width:9px; height:9px; border-radius:3px;
    flex:none; }
  .viz-root .contrib .cn { flex:1 1 auto; min-width:0; overflow:hidden;
    text-overflow:ellipsis; white-space:nowrap; font-variant-numeric:tabular-nums; }
  .viz-root .contrib .cv { flex:none; font-variant-numeric:tabular-nums;
    color:var(--text-secondary); }
  .viz-root .more { color:var(--muted); font-size:11.5px; padding:3px 5px; }

  /* -- scoring that failed, as its own state ---------------------------
   * "The service had no opinion" and "the request carrying this call fell
   * over" are different facts, and only one of them is about the data. The
   * colour comes from config (scoring.json), so what "we could not tell
   * you" looks like is a deployment's decision; --scerr carries it. */
  .viz-root .srail.errored { background:var(--scerr); opacity:.55;
    background-image:repeating-linear-gradient(45deg,
      rgba(255,255,255,.45), rgba(255,255,255,.45) 2px,
      transparent 2px, transparent 4px); }
  .viz-root .tcap.errored { border-inline-start-color:var(--scerr); }
  .viz-root .tscore.errored { background:transparent; color:var(--scerr);
    border:1px solid var(--scerr); font-weight:600; }
  .viz-root .graph .gedge.errored .edge { stroke:var(--scerr);
    stroke-dasharray:5 3; opacity:.85; }
  .viz-root .graph .gedge.errored .ehead { fill:var(--scerr); }

  /* -- a run of calls, one tab each --------------------------------------
   *
   * The graph merges consecutive calls between the same two numbers into one
   * arrow; this is where that merge comes apart again. Each tab carries the
   * position in the run, when it started and what it scored, so the whole run
   * is legible without opening any of them -- and the score chip is the same
   * ramp colour the rest of the page paints with, because a second scale for
   * the same number is a second scale to learn.
   *
   * They wrap rather than scroll sideways: a run of eleven calls is a run of
   * eleven calls, and a strip that hides half of them behind an invisible
   * overflow would be worse than the merge it exists to undo. */
  .viz-root .ctabs { display:flex; flex-wrap:wrap; gap:4px; }
  .viz-root .ctab { font:inherit; font-size:11px; cursor:pointer;
    display:inline-flex; align-items:center; gap:6px; padding:3px 8px 3px 4px;
    border:1px solid var(--border); border-radius:8px;
    background:var(--plane); color:var(--text-secondary);
    font-variant-numeric:tabular-nums; }
  .viz-root .ctab:hover { color:var(--text-primary); background:var(--hit); }
  .viz-root .ctab.on { border-color:var(--L2); color:var(--text-primary);
    background:var(--surface-1); box-shadow:inset 0 0 0 1px var(--L2); }
  .viz-root .ctab .cti { min-width:16px; height:16px; border-radius:5px;
    display:inline-flex; align-items:center; justify-content:center;
    background:var(--hit); color:var(--text-secondary); font-size:10px;
    font-weight:700; }
  .viz-root .ctab.on .cti { background:var(--L2); color:#fff; }
  .viz-root .ctab .ctt { opacity:.85; }
  /* The score, in its own colour -- the chip is the data, the label never is.
   * Its ink comes from the ramp too (--scf), because the middle of the ramp is
   * far too light to carry white text. */
  .viz-root .ctab .ctv { min-width:20px; text-align:center; border-radius:5px;
    padding:1px 4px; font-size:10px; font-weight:700;
    background:var(--sc); color:var(--scf); }
  /* The two answerless states are drawn as outlines rather than fills: their
   * colour is configuration (scoring.json) and no text colour can be promised
   * to sit on a value a deployment picked. */
  .viz-root .ctab.unscored .ctv, .viz-root .ctab.errored .ctv {
    background:transparent; color:var(--stc); border:1px solid var(--stc);
    font-weight:600; }

  /* -- what was said, in the call's own details -------------------------
   *
   * A transcript is a conversation, so it is drawn as one: turns in bubbles,
   * one side per speaker, newest at the bottom. The shape is borrowed on
   * purpose -- everybody can already read it, and a reader recognises "these
   * two are talking" before they have read a word.
   *
   * What it does NOT borrow is the claim. The sides are the ENGINE's speaker
   * labels, not the call's caller and receiver: a mapping the engine did not
   * make is a guess, and a guess about who said what is the worst kind to make
   * quietly. So every run of turns is chipped with the label the engine gave
   * it, and the side is only a way of separating them on screen. */
  .viz-root .chat { background:var(--chat-ground); border-radius:10px;
    padding:9px 10px; display:flex; flex-direction:column; gap:5px;
    max-height:340px; overflow-y:auto; }
  .viz-root .bub { max-width:84%; padding:6px 9px 4px; border-radius:11px;
    font-size:12.5px; line-height:1.42; box-shadow:0 1px 1px rgba(0,0,0,.07); }
  /* Whichever side a turn is on, it is the READING side: align-self resolves
   * against the writing direction, so an RTL page mirrors the thread without
   * a second rule. */
  .viz-root .bub.side-0 { align-self:flex-start; background:var(--chat-them);
    border-start-start-radius:3px; }
  .viz-root .bub.side-1 { align-self:flex-end; background:var(--chat-me);
    border-start-end-radius:3px; }
  .viz-root .bub .who { font-size:10px; font-weight:700; margin-bottom:2px;
    color:var(--chat-name); letter-spacing:.02em; }
  .viz-root .bub .tx { overflow-wrap:anywhere; }
  /* The timestamp tucks under the last line, the way a chat client does it --
   * an offset into the call, never a wall clock. */
  .viz-root .bub .at { float:inline-end; font-size:9.5px; color:var(--muted);
    font-variant-numeric:tabular-nums; margin-inline-start:8px;
    padding-top:4px; }
  .viz-root .chat-meta { font-size:10.5px; color:var(--muted); margin-bottom:6px;
    font-variant-numeric:tabular-nums; }
  .viz-root .sp-load { font:inherit; font-size:12px; cursor:pointer;
    padding:5px 11px; border:1px solid var(--border); border-radius:8px;
    background:var(--surface-1); color:var(--text-secondary); }
  .viz-root .sp-load:hover { color:var(--text-primary); }
  .viz-root .sp-load[disabled] { cursor:default; opacity:.6; }

  /* -- one tree, foldable and focusable ---------------------------------
   * A forest of forty trees in one scroll is unreadable however good each
   * tree is. So a caption is a control: fold this tree away, or put it on
   * its own with everything else out of the way. */
  .viz-root .tcap { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .viz-root .tcap .fold { font:inherit; font-size:10px; width:17px; height:17px;
    flex:none; border:1px solid var(--border); border-radius:5px; cursor:pointer;
    background:var(--plane); color:var(--text-secondary); line-height:1; padding:0; }
  .viz-root .tcap .cap-text { flex:1 1 auto; min-width:0; }
  .viz-root .tcap .tact { font:inherit; font-size:10.5px; cursor:pointer;
    padding:1px 9px; border:1px solid var(--border); border-radius:999px;
    background:var(--plane); color:var(--text-secondary);
    text-transform:none; letter-spacing:0; flex:none; }
  .viz-root .tcap .tact:hover { color:var(--text-primary); background:var(--hit); }
  .viz-root .tsec.folded > *:not(.tcap) { display:none; }
  .viz-root .focused { display:flex; align-items:center; gap:8px;
    font-size:12px; color:var(--text-secondary); margin-bottom:10px;
    padding:7px 12px; background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; }
  .viz-root .focused b { color:var(--text-primary); }
  .viz-root select.ghost { padding-inline-end:6px; }

  /* -- the graph, at a size you choose ----------------------------------
   * "Enlarge" fills the screen with the panel; this is the other axis of the
   * same problem -- a forty-number subgraph is legible at 60% and a two-number
   * one is not legible at 100%. Scaling the SVG rather than the container
   * keeps the layout arithmetic in one coordinate system: nodes are dragged in
   * viewBox units and the pan scroller measures rendered pixels, so the zoom
   * has to be a transform on the drawing and a matching size on its box. */
  .viz-root .gwrap { position:relative; }
  .viz-root .gscale { transform-origin:top left; }
  .viz-root[dir="rtl"] .gscale { transform-origin:top right; }
  .viz-root .zoom { display:flex; align-items:center; gap:2px; flex:none;
    background:var(--surface-1); border:1px solid var(--border);
    border-radius:8px; padding:2px; }
  .viz-root .zoom button { font:inherit; font-size:12px; line-height:1;
    border:0; background:transparent; color:var(--text-secondary);
    cursor:pointer; padding:5px 9px; border-radius:6px; }
  .viz-root .zoom button:hover { background:var(--hit); color:var(--text-primary); }
  .viz-root .zoom .zlevel { font-size:11.5px; color:var(--text-secondary);
    min-width:42px; text-align:center; font-variant-numeric:tabular-nums; }

  /* -- analysis ---------------------------------------------------------
   * The four forest views answer "what happened". This one answers "what is
   * worth looking at" -- who carried the traffic, when it happened, how
   * tightly the calls followed each other, which trees to open first.
   *
   * Every chart here follows the same small set of rules, and they are worth
   * stating because breaking one is what makes a chart look busy rather than
   * quiet: thin marks, one hue unless the series ARE the subject, a hairline
   * baseline, values labelled selectively rather than on every mark, and text
   * that never wears the data's colour. */
  .viz-root .an { display:grid; gap:14px;
    grid-template-columns:repeat(auto-fit, minmax(330px, 1fr)); }
  .viz-root .an .wide { grid-column:1 / -1; }
  .viz-root .card { background:var(--surface-1); border:1px solid var(--border);
    border-radius:12px; padding:14px 16px 16px; min-width:0; }
  .viz-root .card h3 { margin:0; font-size:13px; font-weight:600;
    color:var(--text-primary); }
  .viz-root .card .sub2 { margin:2px 0 12px; font-size:11.5px;
    color:var(--muted); }
  .viz-root .card .empty { padding:6px 0; }

  /* Two series, so a legend is always present -- colour-matching alone is
   * never the identity channel. */
  .viz-root .keys { display:flex; gap:14px; flex-wrap:wrap; margin-bottom:10px;
    font-size:11.5px; color:var(--text-secondary); }
  .viz-root .key { display:flex; align-items:center; gap:5px; }
  .viz-root .key i { width:9px; height:9px; border-radius:2px; flex:none;
    display:inline-block; font-style:normal; }

  /* Horizontal bars: a label column, then one track per row. The hit target is
   * the whole row, not the bar, so a one-call bar is as easy to hover as a
   * forty-call one. */
  .viz-root .hrow { display:flex; align-items:center; gap:10px; padding:3px 4px;
    border-radius:7px; min-height:26px; }
  .viz-root .hrow:hover { background:var(--hit); }
  .viz-root .hrow .hlab { flex:0 0 34%; min-width:0; font-size:12px;
    overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .viz-root .hrow .hlab small { display:block; color:var(--muted);
    font-size:10.5px; font-variant-numeric:tabular-nums; }
  .viz-root .htrack { flex:1 1 auto; min-width:0; display:flex; gap:2px;
    align-items:center; }
  /* 2px of surface between segments -- the separator is the gap, never a
   * stroke, which would add ink that is not data. */
  .viz-root .hseg { height:14px; min-width:2px;
    border-start-end-radius:4px; border-end-end-radius:4px; }
  .viz-root .hseg + .hseg { border-start-start-radius:0; border-end-start-radius:0; }
  .viz-root .hval { flex:none; font-size:11.5px; color:var(--text-secondary);
    font-variant-numeric:tabular-nums; min-width:26px; text-align:end; }

  /* Columns: one baseline, caps rounded, the leftover of each slot left as
   * air rather than filled. The x-axis band is inside the card's height, so
   * the labels never push the plot into a nested scrollbar. */
  .viz-root .cols { display:flex; align-items:flex-end; gap:3px; height:132px;
    border-bottom:1px solid var(--baseline); padding-bottom:0; }
  .viz-root .colslot { flex:1 1 0; min-width:0; height:100%; display:flex;
    flex-direction:column; justify-content:flex-end; align-items:center;
    border-radius:6px 6px 0 0; }
  .viz-root .colslot:hover { background:var(--hit); }
  .viz-root .colbar { width:100%; max-width:22px; border-radius:4px 4px 0 0;
    background:var(--series-1); min-height:2px; }
  .viz-root .colcap { font-size:10px; color:var(--text-secondary);
    font-variant-numeric:tabular-nums; margin-bottom:3px; }
  .viz-root .colx { display:flex; gap:3px; margin-top:5px; }
  .viz-root .colxl { flex:1 1 0; min-width:0; text-align:center; font-size:10px;
    color:var(--muted); font-variant-numeric:tabular-nums;
    overflow:hidden; white-space:nowrap; }
  /* A zero line for a histogram that has a meaningful zero (the gap chart's
   * overlap boundary). Solid hairline: dashing would read as a threshold. */
  .viz-root .zeroline { position:relative; }
  .viz-root .zeromark { position:absolute; top:0; bottom:0; width:1px;
    background:var(--text-secondary); opacity:.55; }
  .viz-root .zerotag { font-size:10px; color:var(--muted); margin-top:4px; }

  /* -- who called whom, as a grid --------------------------------------
   * The one view here that is not a variant of the others: a matrix reads
   * reciprocity and one-sidedness at a glance, which a tree cannot show and a
   * bar chart flattens away. A calls B twenty times and B never calls back is
   * a shape you see immediately in a grid and have to work out from anything
   * else. One hue, light to dark, because the cell encodes magnitude. */
  .viz-root .mx { display:grid; gap:2px; font-size:10px; overflow-x:auto; }
  .viz-root .mx-h { color:var(--muted); font-size:10px; white-space:nowrap;
    overflow:hidden; text-overflow:ellipsis; align-self:end; padding-bottom:2px; }
  .viz-root .mx-r { color:var(--text-secondary); font-size:10.5px;
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
    padding-inline-end:6px; align-self:center; text-align:end; }
  .viz-root .mx-c { aspect-ratio:1; border-radius:3px; background:var(--plane);
    border:1px solid var(--grid); cursor:pointer; min-height:18px; }
  .viz-root .mx-c.on { border-color:transparent; }
  .viz-root .mx-c:hover { outline:2px solid var(--text-primary);
    outline-offset:-1px; }
  .viz-root .mx-c.self { background:repeating-linear-gradient(45deg,
    var(--grid), var(--grid) 2px, transparent 2px, transparent 4px);
    cursor:default; }
  /* A ramp with no key is decoration -- and a sequential scale especially,
   * where the reader has no way to guess what dark means. */
  .viz-root .mxkey { display:flex; align-items:center; gap:7px; margin-top:10px;
    font-size:11px; color:var(--muted); }
  .viz-root .mxramp { width:110px; height:8px; border-radius:4px; }

  /* The ranked table is a table on purpose: past about seven rows that all
   * carry meaning, a chart stops being the clearer form. */
  .viz-root .atable { width:100%; border-collapse:collapse; font-size:12px; }
  .viz-root .atable th { text-align:start; font-size:10.5px; color:var(--muted);
    text-transform:uppercase; letter-spacing:.04em; font-weight:600;
    padding:0 8px 6px; border-bottom:1px solid var(--grid); }
  .viz-root .atable td { padding:5px 8px; border-bottom:1px solid var(--grid);
    white-space:nowrap; }
  .viz-root .atable tbody tr { cursor:pointer; }
  .viz-root .atable tbody tr:hover { background:var(--hit); }
  .viz-root .atable td.n { font-variant-numeric:tabular-nums; }
  .viz-root .atable .barcell { width:34%; min-width:90px; }
  .viz-root .atable .minibar { height:8px; border-radius:3px;
    background:var(--series-1); min-width:2px; }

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
      "chip.maxCall": "max call",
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
      "tab.cards": "Cards",
      "tab.cards.t": "The same graph, with every number drawn as its identity " +
        "card — face, name, role and tags",
      "cards.traffic": "{placed} placed · {received} received",
      "tab.tree": "Tree",
      "tab.timeline": "Timeline",
      "tab.table": "Table",
      "tab.analysis": "Analysis",

      "zoom.in": "Zoom in",
      "zoom.out": "Zoom out",
      "zoom.fit": "Fit",
      "zoom.fit.t": "Scale the whole forest to the width of the panel",
      "zoom.reset": "100%",
      "zoom.reset.t": "Back to actual size",
      "zoom.aria": "Zoom",

      "an.title": "What is worth looking at",
      "an.note": "The other views show what happened. These answer which parts " +
        "of it to open first — and every number here is drawn from the calls " +
        "on screen, so filtering or focusing a tree changes them.",
      "an.empty": "Nothing to analyse yet.",

      "an.kpi.pairs": "pairs",
      "an.kpi.pairs.t": "distinct number pairs that spoke, in either direction",
      "an.kpi.median": "median call",
      "an.kpi.median.t": "half the calls are shorter than this, half longer -- a " +
        "median rather than a mean, because one very long call would drag a mean",
      "an.kpi.busiest": "busiest hour",
      "an.kpi.busiest.t": "the hour of the day with the most calls, UTC",
      "an.kpi.repeats": "repeat pairs",
      "an.kpi.repeats.t": "pairs that spoke more than once inside one tree",
      "an.kpi.scored": "scored",
      "an.kpi.scored.t": "share of calls the scoring service returned a number for",
      "an.kpi.spoken": "transcribed",
      "an.kpi.spoken.t": "share of calls a transcript was fetched for",

      "an.parties": "Busiest numbers",
      "an.parties.note": "Who carried the traffic. Each bar is one party's calls, " +
        "split by which side of them it was on.",
      "an.placed": "placed",
      "an.received": "received",
      "an.parties.tip": "{name} · {placed} placed, {received} received, " +
        "{total} in total",

      "an.when": "When the calls happened",
      "an.when.note": "Calls per {bucket} across the whole range. A cascade is a " +
        "spike; background traffic is flat.",
      "an.when.tip": "{when} · {count} call(s)",

      "an.gaps": "How closely calls followed one another",
      "an.gaps.note": "The gap between a call and the one it extends — the " +
        "quantity the linking rule actually tests. Left of the line the two " +
        "calls overlapped.",
      "an.gaps.tip": "{range} · {count} call(s)",
      "an.gaps.overlap": "overlap",
      "an.gaps.after": "after",

      "an.durations": "How long the calls were",
      "an.durations.note": "Every call in the forest, by length.",

      "logic.applied": "Logics applied",
      "logic.fired": "fired",
      "logic.scale": "Each on the same 0–{max} scale as the call's own score.",

      "an.logics": "Which logics are firing",
      "an.logics.note": "Across the {total} call(s) on screen. A rule that " +
        "fires on nearly all of them is describing the dataset, not the case — " +
        "which one call can never tell you. Click one to narrow to it.",
      "an.logics.mean": "avg {score}",
      "an.logics.onCalls": "fired on",
      "an.logics.average": "average score",
      "an.logics.highest": "highest",

      "an.matrix": "Who called whom",
      "an.matrix.note": "Rows call, columns are called. Darker is more calls. " +
        "A dark cell with nothing opposite it is a one-way relationship — the " +
        "shape a tree cannot show you.",
      "an.matrix.tip": "{from} → {to} · {count} call(s)",
      "an.matrix.none": "{from} never called {to}",
      "an.matrix.self": "the same number",
      "an.matrix.least": "1 call",
      "an.matrix.most": "{count} calls",

      "an.trees": "Trees, ranked",
      "an.trees.time": "Trees, in the order they happened",
      "an.trees.note": "Click a row to put that tree on its own in every view.",
      "an.th.tree": "tree",
      "an.th.seed": "seed",
      "an.th.calls": "calls",
      "an.th.tiers": "tiers",
      "an.th.width": "width",
      "an.th.span": "lasted",
      "an.th.score": "score",
      "an.th.coverage": "from",
      "an.coverage": "{scored}/{total}",

      "build.title": "Still building",
      "build.note": "{calls} call(s) so far, across {layers} layer(s). This is the " +
        "forest as it stands — it will keep growing.",

      "filter.placeholder": "Identification, number, call id, words spoken…",
      "filter.aria": "Filter",
      "btn.expandAll": "Expand all",
      "btn.collapseAll": "Collapse all",
      "btn.depth": "Depth",
      "btn.depth.t": "Open every tree down to this layer and fold the rest",
      "sort.label": "Order",
      "sort.t": "Which tree to read first. It changes the order only -- a tree " +
        "keeps its number, so tree 3 is tree 3 in either order.",
      "sort.score": "by grade",
      "sort.time": "chronological",
      "grade.label": "Grade",
      "grade.what": "what the grade filter applies to",
      "grade.trees": "trees",
      "grade.calls": "calls",
      "grade.min": "min",
      "grade.max": "max",
      "grade.unscored": "hide unscored",
      "grade.unscored.t": "Unscored is not a score of zero, so it is not below " +
        "a minimum either — trees and calls the service had no opinion about " +
        "are kept until you say otherwise.",
      "grade.clear": "clear",
      "grade.countTrees": "showing {shown} of {total} tree(s)",
      "grade.countCalls": "showing {shown} of {total} call(s) — a filtered " +
        "call is hidden where it is listed and faded where it is a link, " +
        "because a chain cannot lose a link without lying about the chain",
      "btn.depth.all": "all",
      "btn.details": "Details",
      "btn.details.t": "The panel that keeps a call, a number or a tree on screen " +
        "after you click it, so reading it needs no pointer",

      "insp.title": "Details",
      "insp.idle": "Click a call, a number, or a tree caption. What you pick stays " +
        "here until you pick something else.",
      "insp.kind.call": "call",
      "insp.kind.party": "number",
      "insp.kind.tree": "tree",
      "insp.caller": "Caller",
      "insp.receiver": "Receiver",
      "insp.when": "When",
      "insp.identity": "Identity",
      "insp.noCard": "No card came back for this number.",
      "insp.noCards": "This build did not ask for identity cards.",
      "insp.activity": "Activity",
      "insp.inTrees": "trees",
      "insp.score": "Score",
      "insp.why": "Why this score",
      "insp.whyService": "What the service said",
      "insp.contrib": "The calls it was folded from",
      "insp.contribMore": "and {count} more",
      "insp.transcript": "What was said",
      "insp.noTranscript": "No transcript for this call.",
      "insp.tree": "This tree",
      "insp.goTree": "Focus this tree",
      "insp.calls": "calls",
      "insp.tiers": "tiers",
      "insp.width": "width",
      "insp.roots": "root calls",

      "ident.tags": "Tags",
      "ident.note": "Note",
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
      "tip.topScore": "highest score in the run",
      "tip.first": "first",
      "tip.last": "last",
      "tip.totalTalk": "total talk",
      "tip.gapToParent": "gap to parent",
      "tip.overlapValue": "{gap} overlap",

      "lin.track": "track",
      "lin.idle": "nothing selected — click a number, or a call",
      "lin.clear": "Clear",
      "lin.pair": "pair",
      "lin.pairSummary": "· {calls} call(s) between them in this tree{when}",
      "lin.pairElsewhere": " · {count} more between them elsewhere in the forest",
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
      "score.legend.time": "Trees in the order they happened; colour is the score",
      "score.how.max": "highest",
      "score.how.mean": "mean",
      "score.how.sum": "sum",
      "score.partial": "{count} tree(s) came back unscored and sit at the end.",
      "score.partial.time": "{count} tree(s) came back unscored.",
      "score.failed": "Scoring did not complete: {reason}",
      "score.errored": "not scored — request failed",
      "score.t.callError": "The request carrying this call's score failed, so " +
        "nothing has judged it. That is not the same as a service with no opinion.",
      "score.t.treeError": "No score: the request carrying {count} of this tree's " +
        "calls failed. Nothing has judged it — this is a broken lookup, not a dull tree.",
      "score.brokeTrees": "{count} tree(s) could not be scored at all: the request " +
        "carrying their calls failed.",
      "score.legend.unscored": "no opinion",
      "score.legend.errored": "request failed",
      "score.why.max": "{score} is the highest of the {scored} scored call(s) in " +
        "this tree, of {total}.",
      "score.why.mean": "{score} is the mean of the {scored} scored call(s) in this " +
        "tree, of {total}.",
      "score.why.sum": "{score} is the sum of the {scored} scored call(s) in this " +
        "tree, of {total}.",
      "score.why.unscored": "No score: the service returned nothing for any of this " +
        "tree's {total} call(s). Unscored is not zero — it sorts after every tree " +
        "that has a number.",
      "score.why.error": "No score: the request carrying {failed} of this tree's " +
        "{total} call(s) failed.",
      "score.why.call": "The service scored this call {score} of {max}. A tree's " +
        "number is folded from calls like this one.",
      "score.why.callNone": "The service returned no score for this call.",
      "score.why.noReasons": "The service gave no reasons — only the number.",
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

      "tree.fold": "Fold this tree away",
      "tree.unfold": "Open this tree",
      "tree.focus": "Focus",
      "tree.focus.t": "Show this tree on its own, in every view",
      "tree.focused": "Showing one tree on its own.",
      "tree.showAll": "Show every tree",

      "run.title": "These two spoke {count} times in a row",
      "run.note": "One tab per call: each has its own score and its own words. " +
        "The arrow in the graph is painted by the highest of them.",
      "run.noteNoScores": "One tab per call. The graph draws the run as a " +
        "single arrow; each call still has its own words.",
      "run.tab.t": "call {index} of {count}, started {time} — #{id}",
      "run.of": "— call {index} of {count}",

      "speech.load": "Fetch transcript",
      "speech.loading": "Fetching…",
      "speech.at.t": "the engine measured this {offset} after the call started",
      "speech.langs": "Transcript language",
      "speech.caller": "caller",
      "speech.receiver": "receiver",
      "speech.party": "the {side} on this call, {number} — the service labelled " +
        "this channel {speaker}",
      "speech.failed": "Could not fetch it: {reason}",
      "speech.offline": "This page carries the transcripts it was built with. " +
        "Fetching one now needs the live app.",
      "speech.segments": "{count} turn(s)",
      "speech.engine": "engine {engine}",
      "speech.language": "language {language}",
      "speech.speaker": "the engine labelled this speaker {speaker} — not " +
        "necessarily the caller or the receiver",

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
      "chip.maxCall": "שיחה מרבית",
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
      "tab.cards": "כרטיסים",
      "tab.cards.t": "אותו גרף, כשכל מספר מצויר ככרטיס הזהות שלו — תמונה, שם, " +
        "תפקיד ותגיות",
      "cards.traffic": "{placed} יוצאות · {received} נכנסות",
      "tab.tree": "עץ",
      "tab.timeline": "ציר זמן",
      "tab.table": "טבלה",
      "tab.analysis": "ניתוח",

      "zoom.in": "התקרבות",
      "zoom.out": "התרחקות",
      "zoom.fit": "התאמה",
      "zoom.fit.t": "התאם את כל היער לרוחב החלונית",
      "zoom.reset": "100%",
      "zoom.reset.t": "חזרה לגודל המקורי",
      "zoom.aria": "מרחק תצוגה",

      "an.title": "במה כדאי להסתכל",
      "an.note": "התצוגות האחרות מראות מה קרה. כאן רואים במה להתחיל — וכל מספר " +
        "כאן מחושב מהשיחות שעל המסך, כך שסינון או התמקדות בעץ משנים אותו.",
      "an.empty": "אין עדיין מה לנתח.",

      "an.kpi.pairs": "זוגות",
      "an.kpi.pairs.t": "זוגות מספרים ייחודיים ששוחחו, בכל כיוון",
      "an.kpi.median": "חציון שיחה",
      "an.kpi.median.t": "מחצית השיחות קצרות מכך ומחצית ארוכות יותר — חציון ולא " +
        "ממוצע, כי שיחה ארוכה אחת הייתה מטה ממוצע",
      "an.kpi.busiest": "השעה העמוסה",
      "an.kpi.busiest.t": "השעה ביממה עם הכי הרבה שיחות, ב‑UTC",
      "an.kpi.repeats": "זוגות חוזרים",
      "an.kpi.repeats.t": "זוגות ששוחחו יותר מפעם אחת בתוך עץ אחד",
      "an.kpi.scored": "דורגו",
      "an.kpi.scored.t": "שיעור השיחות שעבורן שירות הדירוג החזיר מספר",
      "an.kpi.spoken": "תומללו",
      "an.kpi.spoken.t": "שיעור השיחות שעבורן נשלף תמלול",

      "an.parties": "המספרים העמוסים",
      "an.parties.note": "מי נשא את התעבורה. כל עמודה היא השיחות של צד אחד, " +
        "מפוצלות לפי הצד שבו היה.",
      "an.placed": "יוצאות",
      "an.received": "נכנסות",
      "an.parties.tip": "{name} · {placed} יוצאות, {received} נכנסות, " +
        "{total} בסך הכול",

      "an.when": "מתי התרחשו השיחות",
      "an.when.note": "שיחות לכל {bucket} על פני כל הטווח. מפל נראה כקפיצה; " +
        "תעבורת רקע נראית שטוחה.",
      "an.when.tip": "{when} · {count} שיחות",

      "an.gaps": "כמה צמוד עקבו השיחות זו אחר זו",
      "an.gaps.note": "הפער בין שיחה לשיחה שהיא מאריכה — הכמות שכלל הקישור באמת " +
        "בודק. משמאל לקו השיחות חפפו.",
      "an.gaps.tip": "{range} · {count} שיחות",
      "an.gaps.overlap": "חפיפה",
      "an.gaps.after": "אחרי",

      "an.durations": "כמה ארכו השיחות",
      "an.durations.note": "כל שיחה ביער, לפי אורך.",

      "logic.applied": "לוגיקות שהופעלו",
      "logic.fired": "הופעלה",
      "logic.scale": "כל אחת על אותו סולם 0–{max} כמו הציון של השיחה עצמה.",

      "an.logics": "אילו לוגיקות מופעלות",
      "an.logics.note": "מתוך {total} השיחות שעל המסך. כלל שמופעל כמעט על " +
        "כולן מתאר את מאגר הנתונים, לא את המקרה — וזה משהו ששיחה אחת לעולם " +
        "לא תגלה. לחיצה על כלל מצמצמת אליו.",
      "an.logics.mean": "ממוצע {score}",
      "an.logics.onCalls": "הופעלה על",
      "an.logics.average": "ציון ממוצע",
      "an.logics.highest": "הגבוה ביותר",

      "an.matrix": "מי התקשר למי",
      "an.matrix.note": "השורות מתקשרות, העמודות נענות. כהה יותר פירושו יותר " +
        "שיחות. תא כהה שאין לו מקביל הוא קשר חד‑כיווני — הצורה שעץ אינו יכול " +
        "להראות.",
      "an.matrix.tip": "{from} ← {to} · {count} שיחות",
      "an.matrix.none": "{from} מעולם לא התקשר אל {to}",
      "an.matrix.self": "אותו מספר",
      "an.matrix.least": "שיחה אחת",
      "an.matrix.most": "{count} שיחות",

      "an.trees": "העצים, מדורגים",
      "an.trees.time": "העצים, לפי סדר התרחשותם",
      "an.trees.note": "לחיצה על שורה מציגה את העץ הזה לבדו בכל התצוגות.",
      "an.th.tree": "עץ",
      "an.th.seed": "זרע",
      "an.th.calls": "שיחות",
      "an.th.tiers": "מפלסים",
      "an.th.width": "רוחב",
      "an.th.span": "נמשך",
      "an.th.score": "ציון",
      "an.th.coverage": "מתוך",
      "an.coverage": "{scored}/{total}",

      "build.title": "עדיין בבנייה",
      "build.note": "{calls} שיחות עד כה, על פני {layers} שכבות. זהו היער כפי " +
        "שהוא כרגע — הוא ימשיך לגדול.",

      "filter.placeholder": "זיהוי, מספר, מזהה שיחה, מילים שנאמרו…",
      "filter.aria": "סינון",
      "btn.expandAll": "פתח הכול",
      "btn.collapseAll": "כווץ הכול",
      "btn.depth": "עומק",
      "btn.depth.t": "פתח כל עץ עד השכבה הזו וקפל את השאר",
      "sort.label": "סדר",
      "sort.t": "באיזה עץ לקרוא קודם. משנה את הסדר בלבד — לכל עץ נשאר המספר " +
        "שלו, כך שעץ 3 הוא עץ 3 בשני הסדרים.",
      "sort.score": "לפי דירוג",
      "sort.time": "כרונולוגי",
      "grade.label": "ציון",
      "grade.what": "על מה חל סינון הציון",
      "grade.trees": "עצים",
      "grade.calls": "שיחות",
      "grade.min": "מ־",
      "grade.max": "עד",
      "grade.unscored": "הסתר ללא ציון",
      "grade.unscored.t": "היעדר ציון אינו ציון אפס, ולכן גם אינו מתחת למינימום " +
        "— עצים ושיחות שלשירות לא הייתה עליהם דעה נשארים עד שמבקשים אחרת.",
      "grade.clear": "ניקוי",
      "grade.countTrees": "מוצגים {shown} מתוך {total} עצים",
      "grade.countCalls": "מוצגות {shown} מתוך {total} שיחות — שיחה שסוננה " +
        "מוסתרת היכן שהיא שורה ודהויה היכן שהיא קישור, כי שרשרת אינה יכולה " +
        "לאבד חוליה בלי לשקר על עצמה",
      "btn.depth.all": "הכול",
      "btn.details": "פרטים",
      "btn.details.t": "החלונית שמשאירה שיחה, מספר או עץ על המסך אחרי הלחיצה, " +
        "כך שהקריאה אינה דורשת סמן",

      "insp.title": "פרטים",
      "insp.idle": "לחץ על שיחה, על מספר או על כותרת של עץ. מה שתבחר יישאר כאן " +
        "עד שתבחר משהו אחר.",
      "insp.kind.call": "שיחה",
      "insp.kind.party": "מספר",
      "insp.kind.tree": "עץ",
      "insp.caller": "מתקשר",
      "insp.receiver": "נמען",
      "insp.when": "מתי",
      "insp.identity": "זהות",
      "insp.noCard": "לא חזר כרטיס עבור המספר הזה.",
      "insp.noCards": "הבנייה הזו לא ביקשה כרטיסי זהות.",
      "insp.activity": "פעילות",
      "insp.inTrees": "עצים",
      "insp.score": "ציון",
      "insp.why": "למה זה הציון",
      "insp.whyService": "מה שהשירות אמר",
      "insp.contrib": "השיחות שמהן חושב",
      "insp.contribMore": "ועוד {count}",
      "insp.transcript": "מה נאמר",
      "insp.noTranscript": "אין תמלול לשיחה הזו.",
      "insp.tree": "העץ הזה",
      "insp.goTree": "התמקד בעץ הזה",
      "insp.calls": "שיחות",
      "insp.tiers": "מפלסים",
      "insp.width": "רוחב",
      "insp.roots": "שיחות שורש",

      "ident.tags": "תגיות",
      "ident.note": "הערה",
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
      "tip.topScore": "הציון הגבוה ברצף",
      "tip.first": "ראשונה",
      "tip.last": "אחרונה",
      "tip.totalTalk": "סך זמן שיחה",
      "tip.gapToParent": "פער מההורה",
      "tip.overlapValue": "חפיפה של {gap}",

      "lin.track": "מסלול",
      "lin.idle": "לא נבחר דבר — לחץ על מספר, או על שיחה",
      "lin.clear": "נקה",
      "lin.pair": "זוג",
      "lin.pairSummary": "· {calls} שיחות ביניהם בעץ הזה{when}",
      "lin.pairElsewhere": " · עוד {count} ביניהם במקומות אחרים ביער",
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
      "score.legend.time": "העצים לפי סדר התרחשותם; הצבע הוא הציון",
      "score.how.max": "הגבוה ביותר",
      "score.how.mean": "הממוצע",
      "score.how.sum": "הסכום",
      "score.partial": "{count} עצים חזרו ללא ציון ומופיעים בסוף.",
      "score.partial.time": "{count} עצים חזרו ללא ציון.",
      "score.failed": "הדירוג לא הושלם: {reason}",
      "score.errored": "לא דורג — הבקשה נכשלה",
      "score.t.callError": "הבקשה שנשאה את הציון של השיחה הזו נכשלה, ולכן איש לא " +
        "שפט אותה. זה אינו כמו שירות שאין לו דעה.",
      "score.t.treeError": "אין ציון: הבקשה שנשאה {count} משיחות העץ הזה נכשלה. " +
        "איש לא שפט אותו — זו תקלה בשליפה, לא עץ משעמם.",
      "score.brokeTrees": "{count} עצים לא ניתנים לדירוג כלל: הבקשה שנשאה את " +
        "שיחותיהם נכשלה.",
      "score.legend.unscored": "אין דעה",
      "score.legend.errored": "הבקשה נכשלה",
      "score.why.max": "{score} הוא הגבוה מבין {scored} השיחות המדורגות בעץ הזה, " +
        "מתוך {total}.",
      "score.why.mean": "{score} הוא הממוצע של {scored} השיחות המדורגות בעץ הזה, " +
        "מתוך {total}.",
      "score.why.sum": "{score} הוא הסכום של {scored} השיחות המדורגות בעץ הזה, " +
        "מתוך {total}.",
      "score.why.unscored": "אין ציון: השירות לא החזיר דבר לאף אחת מ‑{total} " +
        "השיחות בעץ הזה. היעדר ציון אינו אפס — עץ כזה ממוין אחרי כל עץ שיש לו מספר.",
      "score.why.error": "אין ציון: הבקשה שנשאה {failed} מתוך {total} משיחות העץ " +
        "הזה נכשלה.",
      "score.why.call": "השירות נתן לשיחה הזו ציון {score} מתוך {max}. הציון של " +
        "עץ מחושב משיחות כמו זו.",
      "score.why.callNone": "השירות לא החזיר ציון לשיחה הזו.",
      "score.why.noReasons": "השירות לא נימק — רק מספר.",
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

      "tree.fold": "קפל את העץ הזה",
      "tree.unfold": "פתח את העץ הזה",
      "tree.focus": "התמקדות",
      "tree.focus.t": "הצג את העץ הזה לבדו, בכל התצוגות",
      "tree.focused": "מוצג עץ אחד בלבד.",
      "tree.showAll": "הצג את כל העצים",

      "run.title": "השניים האלה שוחחו {count} פעמים ברצף",
      "run.note": "לשונית לכל שיחה: לכל אחת ציון משלה ומילים משלה. החץ בגרף " +
        "צבוע לפי הגבוה מביניהם.",
      "run.noteNoScores": "לשונית לכל שיחה. הגרף מצייר את הרצף כחץ אחד; לכל " +
        "שיחה עדיין יש מילים משלה.",
      "run.tab.t": "שיחה {index} מתוך {count}, התחילה ב‑{time} — ‏#{id}",
      "run.of": "— שיחה {index} מתוך {count}",

      "speech.load": "שליפת תמלול",
      "speech.loading": "שולף…",
      "speech.at.t": "המנוע מדד זאת {offset} אחרי תחילת השיחה",
      "speech.langs": "שפת התמלול",
      "speech.caller": "המתקשר",
      "speech.receiver": "הנמען",
      "speech.party": "{side} בשיחה הזו, {number} — השירות סימן את הערוץ הזה " +
        "כ‑{speaker}",
      "speech.failed": "לא ניתן לשלוף: {reason}",
      "speech.offline": "הדף הזה נושא את התמלולים שאיתם נבנה. שליפה עכשיו דורשת " +
        "את היישום החי.",
      "speech.segments": "{count} תורות",
      "speech.engine": "מנוע {engine}",
      "speech.language": "שפה {language}",
      "speech.speaker": "המנוע סימן את הדובר הזה כ‑{speaker} — לא בהכרח המתקשר " +
        "או הנמען",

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

    /* -- everything derived from the payload ------------------------------
     *
     * Held in one place and rebuilt in one function, because the payload can
     * be REPLACED while the page is open: a build publishes its forest layer
     * by layer, and the app pushes each one in rather than reloading the page
     * (see `update` at the bottom). Reloading would work and would throw away
     * the tab you are on, the numbers you dragged, the call you selected and
     * where you had scrolled to -- every time a layer landed, which is exactly
     * when you are watching.
     *
     * So: nothing below this comment may capture `data` itself. Read these
     * variables instead, and `ingest` keeps them true.
     */
    var SCORES = null, SCORE_BY_KEY, SCALE_MIN = 0, SCALE_MAX = 100;
    var FAILED_CALLS, SCORE_COLORS, REASONS, LOGICS;
    var CARDS, TRANSCRIPTS, TRANSCRIPT_META;
    var flat, parentOf, byId, treeByKey;
    var hasIdents, maxLayer, t0, t1, span, M, down, PARTIAL;

    function ingest(next) {
      data = next || { forests: [] };
      data.forests = data.forests || [];
      PARTIAL = data.partial === true;
      M = data.meta || {};
      down = M.direction === "down";

      /* -- tree scores ----------------------------------------------------
       * An external service scores calls; engine/scores.py folds those into
       * one number per tree and files it under the tree's 1-based position,
       * which is the same number the caption prints. Absent unless the build
       * asked for scores and the deployment has a scoring service, so all of
       * this is a no-op on a payload that has none -- the ordering does not
       * change and no colour is drawn. */
      SCORES = data.scores || null;
      SCORE_BY_KEY = Object.create(null);
      FAILED_CALLS = Object.create(null);
      REASONS = (SCORES && SCORES.reasons) || {};
      // The named rules applied to each call, with what each scored. Present
      // independently of the score itself: a logic that fired is a fact about
      // the call whether or not anything folded it into a number.
      LOGICS = (SCORES && SCORES.logics) || {};
      if (SCORES) {
        (SCORES.trees || []).forEach(function (s) { SCORE_BY_KEY[s.key] = s; });
        // Calls whose REQUEST failed, as opposed to calls the service simply
        // had no opinion about. Two states, two colours -- see scoreState.
        (SCORES.failed || []).forEach(function (id) { FAILED_CALLS[id] = 1; });
      }
      SCALE_MIN = SCORES && SCORES.scale ? SCORES.scale.min : 0;
      SCALE_MAX = SCORES && SCORES.scale ? SCORES.scale.max : 100;
      // What the two answerless states look like is configuration, carried on
      // the report (scoring.json). Defaults here only so a payload written by
      // an older build still draws something sane.
      SCORE_COLORS = (SCORES && SCORES.colors) || {};
      if (!SCORE_COLORS.unscored) SCORE_COLORS.unscored = "#898781";
      if (!SCORE_COLORS.error) SCORE_COLORS.error = "#8e6bb1";
      root.style.setProperty("--scerr", SCORE_COLORS.error);

      // Identity cards, keyed by number, and transcripts, keyed by call id.
      // Both are optional and both are read through accessors, so every view
      // works unchanged on a payload that has neither.
      CARDS = (data.identities && data.identities.cards) || null;
      TRANSCRIPT_META = data.transcripts || null;
      TRANSCRIPTS = (data.transcripts && data.transcripts.items) || null;

      indexForest();
    }

    /* Every node gets a stable id and a link to its parent, so a call can be
     * traced back to the seed from whichever view you are looking at. __tree
     * keys a call to the tree it belongs to: highlighting a number is a
     * question about ONE tree ("how did it reach the seed here?"), so it needs
     * to know where a call sits, not only what it is. */
    function indexForest() {
      flat = [];
      parentOf = Object.create(null);
      byId = Object.create(null);
      treeByKey = Object.create(null);

      data.forests.forEach(function (f, fi) {
        f.trees = f.trees || [];
        f.__index = fi;
        f.trees.forEach(function (t, ti) {
          // A tree's key is its FIRST ROOT CALL, not its position.
          //
          // Position is not stable while a build runs: a later layer can join
          // two trees into one, and every tree after them shifts down. Keying
          // view state -- which tree is focused, which is folded, which the
          // reader selected -- by position would mean a landing layer silently
          // moved you onto a different tree, which is exactly the kind of
          // quiet wrongness this tool must not produce. Keyed by a call id,
          // the worst that happens is the state is dropped when the tree it
          // named stops existing, and dropping it is visible.
          t.__key = fi + ":" + (t.roots.length ? t.roots[0].call_id : ti);
          // The position the caption prints and the score is filed under.
          // Kept on the tree so sorting cannot separate a tree from its own
          // number.
          t.__index = ti + 1;
          t.__seed = f.seed;
          t.__score = SCORE_BY_KEY[fi + ":" + (ti + 1)] || null;
          treeByKey[t.__key] = t;
          // When this tree happened: the EARLIEST call in it, which is the
          // same number its caption prints as "started". Not the root's time
          // -- an up-tree walks backwards, so its root is the LAST thing that
          // happened in it, and ordering by that would put a tree on screen
          // under a date no view of it shows.
          t.__t0 = Infinity;
          t.roots.forEach(function (r) {
            (function walk(n, parent) {
              n.__vid = flat.length;
              n.__tree = t.__key;
              if (n.start < t.__t0) t.__t0 = n.start;
              flat.push(n);
              byId[n.call_id] = n;
              if (parent) parentOf[n.__vid] = parent;
              n.children.forEach(function (c) { walk(c, n); });
            })(r, null);
          });
          if (t.__t0 === Infinity) t.__t0 = 0;
        });
      });

      hasIdents = flat.some(function (n) {
        return n.caller_name || n.receiver_name || cardOf(n.caller) ||
               cardOf(n.receiver);
      });
      maxLayer = flat.length
        ? Math.max.apply(null, flat.map(function (n) { return n.layer; })) : 0;
      t0 = flat.length
        ? Math.min.apply(null, flat.map(function (n) { return n.start; })) : 0;
      t1 = flat.length
        ? Math.max.apply(null, flat.map(function (n) { return n.end; })) : 1;
      span = Math.max(t1 - t0, 1);
    }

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

    /* -- three states, not two --------------------------------------------
     *
     * "none"     this build has no scores at all; draw the row as it always was
     * "scored"   a number came back
     * "unscored" the service was asked and had no opinion
     * "error"    the REQUEST carrying this call failed -- nobody has judged it
     *
     * The last two look the same to a naive reader and mean opposite things:
     * one is a fact about the call, the other is a fault in the plumbing. A
     * grey that covered both would quietly turn an outage into a finding. */
    function scoreState(callId) {
      if (!SCORES) return "none";
      if (callScore(callId) !== null) return "scored";
      return FAILED_CALLS[callId] ? "error" : "unscored";
    }

    /* The named rules applied to one call. Always a list, so every reader can
     * treat "none" and "not asked" the same way -- neither has anything to
     * draw. */
    function logicsOf(callId) {
      return LOGICS[callId] || [];
    }

    /* The colour for a state that has no number behind it. Configuration --
     * see scoring.json -- because what a deployment reads as "we could not
     * tell you" is a decision about its own palette. */
    function stateColor(state) {
      return state === "error" ? SCORE_COLORS.error : SCORE_COLORS.unscored;
    }

    /* -- identity ---------------------------------------------------------
     *
     * A card, when a directory had one. Every reader of this goes through the
     * same three-step preference, and it is the reason a card improves every
     * view at once rather than only the one that shows the card: what the
     * directory calls this party, else what the CDR's own identification says,
     * else the number -- which is always something. */
    function cardOf(number) {
      if (!CARDS || !number) return null;
      return CARDS[number] || null;
    }

    function displayFor(number, ident) {
      var card = cardOf(number);
      if (card && card.display) return card.display;
      return ident || "";
    }

    /* Up to two initials from a display name, for a card with no picture. Read
     * off the first strong characters of the first two words, so it works the
     * same on either script. */
    function initialsOf(text, number) {
      var words = String(text || "").trim().split(/\s+/).filter(Boolean);
      if (!words.length) {
        // No name at all: the last two digits of the number are at least
        // something that differs between two parties on the same screen.
        var digits = String(number || "").replace(/\D/g, "");
        return digits.slice(-2) || "·";
      }
      return (words[0].charAt(0) + (words[1] ? words[1].charAt(0) : ""))
        .toUpperCase();
    }

    /* -- speech -----------------------------------------------------------
     * Transcripts are keyed by call id and every one is optional, so both
     * readers coalesce rather than assuming a shape. */
    function transcriptOf(callId) {
      if (!TRANSCRIPTS) return null;
      return TRANSCRIPTS[callId] || null;
    }

    function hasSpeech() {
      return !!(TRANSCRIPT_META || (TRANSCRIPTS && Object.keys(TRANSCRIPTS).length));
    }

    /* -- one call, several languages --------------------------------------
     *
     * A service can transcribe a call and translate it in the same answer, so
     * a transcript may carry `alternates`: the same conversation, rendered
     * again. They are versions of one call rather than separate transcripts,
     * which is why they ride on the primary one.
     *
     * The choice is a PAGE preference, not a per-call one. A reader who wants
     * English wants it for the next call too, and having to say so again on
     * every call is the kind of small tax that stops a feature being used. It
     * is view state like the folds: a payload replaced mid-build keeps it, and
     * a call that has no version in the chosen language simply shows the one
     * it has -- switching languages must never empty the panel. */
    var speechLang = null;

    function versionsOf(found) {
      if (!found) return [];
      return [found].concat(found.alternates || []);
    }

    function pickSpeech(found) {
      var all = versionsOf(found);
      if (!speechLang) return all[0] || null;
      for (var i = 0; i < all.length; i++) {
        if (all[i].language === speechLang) return all[i];
      }
      return all[0] || null;
    }

    /* The whole of one transcript as searchable text, so the filter box finds
     * a call by something that was said on it and not only by its number. */
    function transcriptText(callId) {
      // Every language of it, not just the one on screen: a reader searching
      // for a word should find the call whether or not they happen to be
      // reading the language it was said in.
      return versionsOf(transcriptOf(callId)).map(function (v) {
        return (v.segments || []).map(function (s) { return s.text || ""; })
          .join(" ");
      }).join(" ");
    }

    /* -- the run of calls an arrow stands for ------------------------------
     *
     * Two numbers often speak several times in a row, and the graph draws that
     * as ONE arrow with a ×N badge on it. So the arrow has to answer for a set
     * of calls that were scored separately.
     *
     * It answers with the HIGHEST of them, and deliberately not with the
     * aggregate a tree uses. A tree is a body of evidence and its number
     * describes the body -- it prints "from 3 of 40" beside itself to say so.
     * An arrow is not that: it is a drawing decision, three calls collapsed
     * into one line because three lines between the same two boxes would be
     * unreadable. Averaging there hides one loud call inside a run of quiet
     * ones with nothing on screen to say it happened. The highest is the one
     * that would make a reader look, and nothing is hidden by showing it:
     * every call in the run has its own tab in the inspector, with its own
     * score on it (see `runOf` and `callTabsHtml`).
     */
    function bundleScore(calls) {
      var best = null;
      for (var i = 0; i < calls.length; i++) {
        var value = callScore(calls[i].call_id);
        if (value !== null && (best === null || value > best)) best = value;
      }
      return best;
    }

    /* Every call this one is drawn beside: the same two numbers, the same
     * direction, the same tree -- which is exactly what a graph edge bundles
     * and what `repeat_index`/`repeat_count` counts. Sorted by time, so a tab
     * strip reads as the conversation ran. A call with no run of its own comes
     * back as a list of one, so callers need no special case. */
    function runOf(n) {
      return flat.filter(function (c) {
        return c.__tree === n.__tree && c.caller === n.caller &&
               c.receiver === n.receiver;
      }).sort(function (a, b) {
        if (a.start !== b.start) return a.start - b.start;
        // Two calls that began in the same second still need one order, and it
        // has to be the same one every time the panel is drawn.
        return a.call_id < b.call_id ? -1 : a.call_id > b.call_id ? 1 : 0;
      });
    }

    /* Paint one row (an indented-view node, or a timeline row) by its call's
     * score. No-op without scores, so an unscored build renders exactly the
     * row it always did. Custom properties rather than inline background, so
     * the .anc/.sel highlight rules can still override by cascade -- what the
     * reader clicked has to stay louder than what the service thought. */
    function paintByScore(el, callId) {
      var state = scoreState(callId);
      if (state === "none") return null;
      if (state !== "scored") {
        el.classList.add(state === "error" ? "errored" : "unscored");
        return null;
      }
      var paint = scoreColor(callScore(callId));
      el.classList.add("scored");
      el.style.setProperty("--sc", paint.bg);
      el.style.setProperty("--sct", paint.tint(0.30));
      return paint;
    }

    /* The leading-edge rail markup for a row. Empty without scores. */
    function railHtml(callId) {
      var state = scoreState(callId);
      if (state === "none") return "";
      if (state === "error") {
        return '<span class="srail errored" title="' +
          esc(T("score.t.callError")) + '"></span>';
      }
      if (state === "unscored") {
        return '<span class="srail unscored" title="' +
          esc(T("score.t.callUnscored")) + '"></span>';
      }
      var value = callScore(callId);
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

    /* How the forest is ORDERED on screen. Two orders, and they answer two
     * different questions:
     *
     *   score   what is worth reading first -- the ranking the scoring
     *           service produced, which is the reason to have asked for it.
     *   time    what happened first. The order the trees occurred in, by the
     *           earliest call in each, which is the order somebody
     *           reconstructing an evening wants and the one every caption
     *           already prints.
     *
     * View state, not data: it survives a payload swap mid-build, like the
     * folds and the focus. It defaults to score because a build that asked for
     * scores asked to be ranked by them, and the control is only offered where
     * there ARE scores -- without them there is nothing to choose between.
     *
     * What it never touches is what a tree is CALLED. `__index` is the build
     * position, the caption prints it and the score is filed under it, so
     * "tree 3" is the same tree in every view, in either order, and in the
     * JSON. Re-ordering the reading is not re-numbering the forest. */
    var sortBy = "score";

    function setSort(next) {
      sortBy = next === "time" ? "time" : "score";
      render();
    }

    /* Trees in display order, each still carrying the index it was built with.
     * Unscored trees keep their build order and sit after every scored one --
     * they were not judged and found dull, they were not judged. */
    function orderedTrees(f) {
      var list = f.trees.slice();
      if (sortBy === "time") {
        return list.sort(function (a, b) {
          return (a.__t0 - b.__t0) || (a.__index - b.__index);
        });
      }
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

    /* -- one tree at a time -----------------------------------------------
     *
     * A forest of forty trees in one scroll is unreadable however good each
     * tree is, and "scroll past the thirty-nine you do not want" is not a
     * reading strategy. Two answers, and they compose:
     *
     *   FOLD    a tree's caption stays, its contents go. Cheap, reversible,
     *           and it keeps the ranking on screen while clearing the room.
     *   FOCUS   one tree, on its own, in EVERY view -- so switching tabs
     *           keeps you on the thing you were looking at rather than
     *           dropping you back into the whole forest.
     *
     * Both are view state, not data: they survive a payload being replaced
     * mid-build, which is exactly when losing your place is most annoying. */
    var focus = null;
    var folded = Object.create(null);
    /* How large the graph is drawn. A forty-number subgraph is unreadable at
     * 100% and a two-number one is unreadable at 60%, so this is a control
     * rather than a constant. It scales the DRAWING, not the container: nodes
     * are dragged in viewBox units and the pan scroller measures rendered
     * pixels, and `bindDrag` divides one by the other -- so a transform on the
     * drawing keeps the drag arithmetic correct at every level for free. */
    var zoom = 1;
    var ZOOM_MIN = 0.3, ZOOM_MAX = 2.5;

    function setZoom(next) {
      var clamped = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, next));
      if (Math.abs(clamped - zoom) < 0.001) return;
      zoom = clamped;
      render();
    }

    /* Scale the widest subgraph to the panel. The one level nobody has to
     * guess at: it is whatever makes the whole forest fit. */
    function fitZoom() {
      var canvas = panel.querySelector(".gcanvas");
      var drawn = panel.querySelector(".gwrap");
      if (!canvas || !drawn) return;
      var available = canvas.clientWidth - 4;
      var natural = parseFloat(drawn.dataset.width || "0");
      if (!(available > 0) || !(natural > 0)) return;
      setZoom(available / natural);
    }

    /* -- narrowing a finished forest by what it scored --------------------
     *
     * The build parameters that drop trees -- `minimal_tree_layers`,
     * `minimal_tree_width` -- are decided before a single call is fetched, and
     * a score is not knowable then. This is the same narrowing, made after the
     * fact and costing nothing: no provider traffic, no re-run, and reversible
     * by emptying a box.
     *
     * TREES or CALLS, because they are different questions. "Which episodes
     * are worth reading" is about a tree's folded number; "which calls did the
     * scorer flag" is about each call's own. Neither is a substitute for the
     * other, and a control that quietly picked one would answer the question
     * nobody asked.
     *
     * UNSCORED IS NOT ZERO, so it is not below a minimum either. A tree the
     * service had no opinion about is kept by default -- dropping it would be
     * reading "we did not say" as "we said low" -- and there is a switch for
     * whoever does want the forest cut down to what was actually judged.
     *
     * It is view state, like the folds and the sort: a payload replaced
     * mid-build keeps it. */
    var grade = { mode: "trees", min: null, max: null, hideUnscored: false };

    function gradeOn() {
      return !!SCORES &&
        (grade.min !== null || grade.max !== null || grade.hideUnscored);
    }

    function inGrade(value) {
      if (value === null || value === undefined) return !grade.hideUnscored;
      if (grade.min !== null && value < grade.min) return false;
      if (grade.max !== null && value > grade.max) return false;
      return true;
    }

    function treeInGrade(t) {
      if (!gradeOn() || grade.mode !== "trees") return true;
      var s = t.__score;
      return inGrade(s && s.score !== null && s.score !== undefined
        ? s.score : null);
    }

    function callInGrade(n) {
      if (!gradeOn() || grade.mode !== "calls") return true;
      return inGrade(callScore(n.call_id));
    }

    function visibleTrees(f) {
      var list = orderedTrees(f);
      if (focus) list = list.filter(function (t) { return t.__key === focus; });
      return grade.mode === "trees" && gradeOn()
        ? list.filter(treeInGrade) : list;
    }

    /* The calls on screen right now -- the table and the analysis read the
     * forest flat, and both have to respect what the other views are showing:
     * the focus, the trees the grade filter dropped, and the calls it dropped.
     */
    function visibleCalls() {
      var keys = Object.create(null);
      data.forests.forEach(function (f) {
        visibleTrees(f).forEach(function (t) { keys[t.__key] = 1; });
      });
      return flat.filter(function (n) {
        return keys[n.__tree] && callInGrade(n);
      });
    }

    function setFocus(key) {
      focus = focus === key ? null : key;
      render();
    }

    root.innerHTML =
      '<div class="building" hidden></div>' +
      '<div class="sub"></div><div class="chips"></div><div class="stats"></div>' +
      '<div class="profile"></div>' +
      // Graph leads: who called whom is the question people arrive with, and
      // the diagram answers it before the indented list does.
      '<div class="bar"><div class="tabs" role="tablist">' +
      '<button role="tab" aria-selected="true" data-view="graph">' + esc(T("tab.graph")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="cards" title="' +
      esc(T("tab.cards.t")) + '">' + esc(T("tab.cards")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="tree">' + esc(T("tab.tree")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="timeline">' + esc(T("tab.timeline")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="table">' + esc(T("tab.table")) + "</button>" +
      '<button role="tab" aria-selected="false" data-view="analysis">' +
      esc(T("tab.analysis")) + "</button></div>" +
      // The query is a phone number or a call id either way, so the box stays LTR.
      '<input type="search" class="q" dir="ltr" placeholder="' + esc(T("filter.placeholder")) +
      '" aria-label="' + esc(T("filter.aria")) + '">' +
      // Ordering sits with the filter rather than with the zoom: both are
      // about which forest you are reading, not how large it is drawn.
      '<label class="ghost x-sortwrap" title="' + esc(T("sort.t")) + '">' +
      esc(T("sort.label")) + ' <select class="x-sort">' +
      '<option value="score">' + esc(T("sort.score")) + "</option>" +
      '<option value="time">' + esc(T("sort.time")) + "</option>" +
      "</select></label>" +
      '<button class="ghost x-expand">' + esc(T("btn.expandAll")) + "</button>" +
      '<button class="ghost x-collapse">' + esc(T("btn.collapseAll")) + "</button>" +
      '<label class="ghost x-depthwrap" title="' + esc(T("btn.depth.t")) + '">' +
      esc(T("btn.depth")) + ' <select class="x-depth"></select></label>' +
      '<button class="ghost x-reset" title="' + esc(T("btn.reset.t")) + '">' +
      esc(T("btn.reset")) + "</button>" +
      '<div class="zoom x-zoom" role="group" aria-label="' + esc(T("zoom.aria")) + '">' +
      '<button class="x-zout" title="' + esc(T("zoom.out")) + '" aria-label="' +
      esc(T("zoom.out")) + '">−</button>' +
      '<span class="zlevel">100%</span>' +
      '<button class="x-zin" title="' + esc(T("zoom.in")) + '" aria-label="' +
      esc(T("zoom.in")) + '">+</button>' +
      '<button class="x-zfit" title="' + esc(T("zoom.fit.t")) + '">' +
      esc(T("zoom.fit")) + "</button></div>" +
      '<button class="ghost x-details" aria-pressed="true" style="margin-inline-start:auto" ' +
      'title="' + esc(T("btn.details.t")) + '">' + esc(T("btn.details")) + "</button>" +
      '<button class="ghost icon x-big" aria-pressed="false" ' +
      'aria-label="' + esc(T("btn.enlarge")) + '" ' +
      'title="' + esc(T("btn.enlarge.t")) + '">' +
      ICON_ENLARGE + "</button></div>" +
      '<div class="gradebar" hidden>' +
      '<span class="glab">' + esc(T("grade.label")) + "</span>" +
      '<select class="x-gmode" aria-label="' + esc(T("grade.what")) + '">' +
      '<option value="trees">' + esc(T("grade.trees")) + "</option>" +
      '<option value="calls">' + esc(T("grade.calls")) + "</option>" +
      "</select>" +
      '<input type="number" class="x-gmin" dir="ltr" aria-label="' +
      esc(T("grade.min")) + '" placeholder="' + esc(T("grade.min")) + '">' +
      '<span class="gdash">–</span>' +
      '<input type="number" class="x-gmax" dir="ltr" aria-label="' +
      esc(T("grade.max")) + '" placeholder="' + esc(T("grade.max")) + '">' +
      '<label class="gunsc" title="' + esc(T("grade.unscored.t")) + '">' +
      '<input type="checkbox" class="x-gunscored"> <span>' +
      esc(T("grade.unscored")) + "</span></label>" +
      '<button class="ghost x-gclear">' + esc(T("grade.clear")) + "</button>" +
      '<span class="gcount"></span></div>' +
      '<div class="legend"></div><div class="focused" hidden></div>' +
      '<div class="lineage idle"></div>' +
      '<div class="work"><div class="panel"></div>' +
      '<aside class="insp"><div class="insp-h">' +
      '<span class="kind">' + esc(T("insp.title")) + "</span>" +
      '<span class="what"></span></div><div class="insp-b"></div></aside></div>';

    var $ = function (s) { return root.querySelector(s); };
    var panel = $(".panel");
    // Where the reader has dragged each graph number, keyed tree|number, so a
    // hand-arranged layout survives switching views and re-rendering.
    var moved = Object.create(null);

    /* The page above the views: what was asked, what came back, and -- while a
     * build is still running -- the fact that it is. Redrawn whenever the
     * payload is replaced, because every number in it changes as layers land. */
    function renderHeader() {
      $(".sub").textContent = T(M.direction === "down" ? "sub.down" : "sub.up");

      var banner = $(".building");
      banner.hidden = !PARTIAL;
      if (PARTIAL) {
        banner.innerHTML = '<span class="pulse" aria-hidden="true"></span>' +
          "<span><b>" + esc(T("build.title")) + "</b> · " +
          esc(T("build.note", {
            calls: flat.length,
            layers: (M.layers_expanded || 0) + 1
          })) + "</span>";
      }

      $(".chips").innerHTML = [
        // The range is two timestamps: an LTR run whatever the language, so it
        // keeps its own arrow and is isolated from the surrounding direction.
        ["chip.range", '<bdi dir="ltr">' + esc(M.start_time) + " → " + esc(M.end_time) + "</bdi>"],
        ["chip.window", dur(M.window)],
        ["chip.maxLayers", M.max_layers],
        ["chip.minCall", dur(M.minimal_call_length)],
        // Only where one was asked for: 0 is "no ceiling", and a chip reading
        // "longest call 0s" would say the opposite of what it means.
        ["chip.maxCall", M.maximal_call_length
          ? dur(M.maximal_call_length) : undefined],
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

      var numbers = Object.create(null);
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
      for (var pl = 0; pl <= maxLayer; pl++) perLayer[pl] = perLayer[pl] || 0;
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
      $(".profile").hidden = !flat.length;
      if (flat.length) {
        $(".profile").innerHTML = '<span class="ptitle">' + esc(T("profile.title")) + "</span>" +
          perLayer.map(function (count, layer) {
            var h = Math.max(Math.round((count / (tallest || 1)) * 42), 2);
            return '<div class="pcol" title="' +
              esc(T("profile.col", { layer: layer, count: count })) + '">' +
              '<span class="pn">' + count + "</span>" +
              '<span class="pbar ' + layClass(layer) + '" style="height:' + h + 'px"></span>' +
              '<span class="pl">' + esc(T("profile.layer", { layer: layer })) + "</span></div>";
          }).join("");
      }

      // identity is never colour-alone: every layer is also named
      $(".legend").innerHTML = "<span>" + esc(T("legend.layer")) + '</span><div class="items">' +
        Array.from({ length: maxLayer + 1 }, function (_, i) {
          return '<span class="item"><span class="sw ' + layClass(i) + '"></span>' +
            (i === 0 ? esc(T("legend.root")) : i) + "</span>";
        }).join("") + "</div>" +
        '<span style="margin-inline-start:auto">' + esc(T("legend.hint")) + "</span>";

      // The depth control only reaches as deep as the forest goes.
      var depth = $(".x-depth");
      if (depth.options.length !== maxLayer + 2) {
        depth.innerHTML = '<option value="-1">' + esc(T("btn.depth.all")) + "</option>" +
          Array.from({ length: maxLayer + 1 }, function (_, i) {
            return '<option value="' + i + '">' + i + "</option>";
          }).join("");
      }
    }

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
      tipEl.innerHTML = tipHead(n.caller, displayFor(n.caller, n.caller_name),
                                n.receiver, displayFor(n.receiver, n.receiver_name)) +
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
          // Which of the several is painting this line, said in words. The
          // colour alone cannot say whether it is the average of the run or
          // its worst call, and those read very differently.
          if (SCORES) {
            var top = bundleScore(bd.calls);
            kv.push([T("tip.topScore"), top === null
              ? esc(T("score.unscored"))
              : esc(String(Math.round(top * 10) / 10))]);
          }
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
          tipHead(bd.from, displayFor(bd.from, rep.caller_name),
                  bd.to, displayFor(bd.to, rep.receiver_name)) +
          kv.map(function (x) {
            return '<div class="r"><span>' + esc(x[0]) + "</span><span>" + x[1] + "</span></div>";
          }).join("");
        placeTip(e);
      });
      el.addEventListener("mouseleave", hideTip);
    }
    /* What the filter box matches a call on. Deliberately wider than what any
     * view prints: the identification is shortened on screen but searched in
     * full, a card's display name and tags are searchable even where only the
     * number is drawn, and the words spoken on a call find the call. Searching
     * for less than is there would make the box lie about what it has. */
    function textKey(n) {
      var parts = [n.caller, n.caller_name || "", n.receiver,
                   n.receiver_name || "", n.call_id];
      [n.caller, n.receiver].forEach(function (number) {
        var card = cardOf(number);
        if (card) {
          parts.push(card.display || "", card.subtitle || "",
                     (card.tags || []).join(" "));
        }
      });
      parts.push(transcriptText(n.call_id));
      // The names of the rules that fired on this call, so a logic can be
      // typed into the box and the forest narrows to where it applied.
      logicsOf(n.call_id).forEach(function (row) { parts.push(row.name); });
      return parts.join(" ").toLowerCase();
    }

    /* -- selection: two questions, two answers ----------------------------
     *
     * Clicking a NUMBER asks "how did this reach the seed?" -- every call on a
     * path between the two lights up, and only inside the tree you clicked in.
     * The same number in another tree is a different episode and stays dim,
     * which is the whole point of trees being disjoint.
     *
     * Clicking a CALL asks "what else did these two say to each other HERE?"
     * -- every call between the same pair lights up, in either direction (A
     * calling B and B calling A is one relationship, not two) and, like a
     * number selection, only inside the tree the clicked call is in.
     *
     * That last part is the same rule for the same reason: trees are disjoint
     * episodes, so the same two numbers in another tree are two other people-
     * shaped facts, not more of this one. It also matches what the ×N edge
     * badge counts and what the details panel's tabs list, both of which are
     * per tree -- and it is the difference between one lit pair of cards and
     * a graph where one number's card lights up in every tree on screen at
     * once. What the pair did elsewhere is said in the strip instead.
     *
     * Clicking a TREE asks "what is this one, and why is it ranked here?" --
     * it lights nothing, because a whole tree lit is a tree with no shape
     * left, and fills the inspector instead.
     *
     * Whichever it is, the answer also goes to the INSPECTOR and stays there.
     * A tooltip is for the glance and is gone the moment you look away, which
     * makes comparing two calls a matter of aiming twice and remembering the
     * first one. Pinning it is what lets you read.
     */

    // {kind:"number", num, tree} | {kind:"pair", key, a, b, call} | {kind:"tree", key}
    //
    // Everything a selection remembers is an ID -- a call id, a number, a tree
    // key -- and never a position. A live build republishes the forest with
    // `__vid`s reassigned by traversal order, so a remembered index would
    // quietly come to mean a different call.
    var selection = null;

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

    /* Every call between one pair of numbers -- inside `treeKey` when given,
     * across the whole forest when not. Both are wanted, for different jobs:
     * the highlight paints one episode, the strip counts the relationship. */
    function callsInPair(key, treeKey) {
      return flat.filter(function (n) {
        return pairKey(n.caller, n.receiver) === key &&
               (treeKey === undefined || n.__tree === treeKey);
      });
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

      if (selection.kind === "tree") {
        // A tree lights nothing -- a whole tree highlighted is a tree with no
        // shape left to read -- so the strip only names what is in the panel.
        var picked = treeByKey[selection.key];
        fillStrip("<span>" + esc(T("insp.kind.tree")) + "</span>" +
          '<span class="hop"><b>' +
          esc(T("tcap.tree", { index: picked ? picked.__index : "?" })) +
          "</b></span>" +
          '<span class="sep">' + esc(picked ? T("seed.summary", {
            trees: 1, calls: picked.calls
          }) : "") + "</span>");
        return;
      }

      if (selection.kind === "pair") {
        // The strip counts what is LIT -- this tree's calls -- because a
        // number beside a highlight that does not match it is the highlight
        // being called a liar. What the pair did in other trees is still
        // reported, as a sentence rather than as paint: the fact is worth
        // having and the extra light was not.
        var here = byId[selection.call];
        var calls = callsInPair(selection.key, here ? here.__tree : undefined);
        var elsewhere = callsInPair(selection.key).length - calls.length;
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
          esc(T("lin.pairSummary", { calls: calls.length, when: when }) +
              (elsewhere ? T("lin.pairElsewhere", { count: elsewhere }) : "")) +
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
        // Confined to the tree the clicked call is in, exactly as a number
        // selection is. The same two numbers speaking inside another tree is
        // another episode, and lighting their boxes there put the answer to
        // "who was on this call" in several places at once -- in the graph
        // most of all, where one number can hold a card in every tree on
        // screen and all of them lit up together.
        //
        // Read off the call rather than remembered on the selection: a live
        // build can move a call into another tree when two trees join, and
        // the highlight has to follow the call, not the key it used to be in.
        var clicked = byId[selection.call];
        if (clicked) {
          treeKey = clicked.__tree;
          callsInPair(selection.key, treeKey).forEach(function (n) {
            lit[n.__vid] = 1;
            strong[n.__vid] = 1;
          });
          strongNums[selection.a] = 1;
          strongNums[selection.b] = 1;
        }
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
      renderInspector();
    }

    /* -- the inspector ----------------------------------------------------
     *
     * Everything the tooltips say, pinned. The tooltips stay -- they are the
     * right thing for a glance while the pointer is already moving -- but they
     * cannot be read from, compared, or copied out of, and they vanish at the
     * exact moment you decide you want a second look. This panel is the same
     * facts, held still, plus the two things a tooltip has no room for at all:
     * the identity card behind a number, and the arithmetic behind a score.
     */
    var inspectorOn = true;

    function inspectorSet(on) {
      inspectorOn = on;
      var button = $(".x-details");
      button.setAttribute("aria-pressed", String(on));
      $(".insp").classList.toggle("hidden", !on);
      if (on) renderInspector();
    }

    function row(label, value) {
      return '<div class="r"><span>' + esc(label) + "</span><span>" +
        value + "</span></div>";
    }

    /* -- the identity ticket ----------------------------------------------
     *
     * A number is eleven digits nobody recognises; a card is a face and a
     * name. Everything on it is optional and everything on it is data: the
     * fields are whatever the directory sent, in the order it sent them, so a
     * service that starts returning one more shows one more here with no
     * change to this file. That is the whole point of the feature -- see
     * identity/config.py.
     */
    function ticketHtml(number, ident, full) {
      var card = cardOf(number);
      var name = displayFor(number, ident);
      var face = card && card.photo
        ? '<img class="face" src="' + esc(card.photo) + '" alt="">'
        : '<span class="face initials ' + layClass(0) + '">' +
          esc(initialsOf(name, number)) + "</span>";
      var head =
        '<div class="ticket">' + face + '<div class="who">' +
        '<div class="nm">' + (name ? "<bdi>" + esc(name) + "</bdi>"
                                   : numberHtml(number)) + "</div>" +
        (card && card.subtitle
          ? '<div class="st"><bdi>' + esc(card.subtitle) + "</bdi></div>" : "") +
        // The number always appears, even when it is also the headline: it is
        // what everything else in the tool is keyed by, and it is what gets
        // copied into the next query.
        '<div class="no">' + numberHtml(number) + "</div>" +
        (card && card.tags && card.tags.length
          ? '<div class="tags">' + card.tags.map(function (tag) {
              return '<span class="tag"><bdi>' + esc(tag) + "</bdi></span>";
            }).join("") + "</div>"
          : "") +
        "</div></div>";

      if (!full) return head;
      var body = "";
      if (card && card.fields && card.fields.length) {
        body += card.fields.map(function (f) {
          return row(f.label, "<bdi>" + esc(f.value) + "</bdi>");
        }).join("");
      }
      if (card && card.note) {
        body += '<div class="ticket-note"><bdi>' + esc(card.note) + "</bdi></div>";
      }
      if (!card) {
        body += '<div class="nocard">' +
          esc(T(CARDS ? "insp.noCard" : "insp.noCards")) + "</div>";
      }
      return head + (body ? '<div style="margin-top:8px">' + body + "</div>" : "");
    }

    /* -- why a score is what it is ----------------------------------------
     *
     * Two halves, and the first one is always available: the FOLD is
     * arithmetic this tool performed over calls it can name, so it can be
     * shown whatever the service does or does not explain. The second half is
     * whatever the service said, marked as its words rather than ours.
     */
    function treeWhyHtml(score) {
      if (!score) return "";
      var shown = score.score === null || score.score === undefined
        ? null : Math.round(score.score * 10) / 10;
      var key = shown === null
        ? (score.state === "error" ? "score.why.error" : "score.why.unscored")
        : (SCORES.aggregate === "max" ? "score.why.max"
          : SCORES.aggregate === "sum" ? "score.why.sum" : "score.why.mean");
      return '<div class="why">' + esc(T(key, {
        score: shown, scored: score.scored_calls, total: score.total_calls,
        failed: score.failed_calls
      })) + "</div>";
    }

    /* The calls a tree's number was folded from, highest first and clickable:
     * "why is this tree at the top" is answered by the call that put it
     * there, and the answer should take you to it. */
    function contributorsHtml(score) {
      var rows = (score && score.contributors) || [];
      if (!rows.length) return "";
      var shown = rows.slice(0, 8);
      return "<h4>" + esc(T("insp.contrib")) + "</h4><div class=\"contribs\">" +
        shown.map(function (c) {
          var paint = scoreColor(c.score);
          return '<button type="button" class="contrib" data-go-call="' +
            esc(c.call_id) + '">' +
            '<span class="dot" style="background:' + paint.bg + '"></span>' +
            '<span class="cn" dir="ltr">#' + esc(c.call_id) + "</span>" +
            '<span class="cv">' + esc(String(Math.round(c.score * 10) / 10)) +
            "</span></button>";
        }).join("") +
        (rows.length > shown.length
          ? '<div class="more">' +
            esc(T("insp.contribMore", { count: rows.length - shown.length })) +
            "</div>"
          : "") + "</div>";
    }

    /* What the service itself said, when it says anything. Rendered from rows
     * it chose the shape of, so a label with no value, a value with no weight
     * and a bare sentence all lay out sensibly. */
    function reasonsHtml(callId) {
      var rows = REASONS[callId];
      if (!rows || !rows.length) return "";
      return "<h4>" + esc(T("insp.whyService")) + '</h4><div class="reasons">' +
        rows.map(function (r) {
          var label = r.label != null ? r.label : (r.name != null ? r.name : "");
          var value = r.value != null ? r.value : "";
          var detail = r.detail != null ? r.detail : "";
          return '<div class="reason">' +
            '<span class="rl"><bdi>' + esc(label) + "</bdi>" +
            (detail ? '<div class="more"><bdi>' + esc(detail) + "</bdi></div>" : "") +
            "</span>" +
            (value !== "" ? '<span class="rv"><bdi>' + esc(value) + "</bdi></span>" : "") +
            (r.weight != null ? '<span class="rw">' + esc(r.weight) + "</span>" : "") +
            "</div>";
        }).join("") + "</div>";
    }

    /* -- the logics applied to a call -------------------------------------
     *
     * The structured half of "why": which named rules fired, and what each of
     * them scored. This is the part a reader can argue with, which is exactly
     * what makes it worth more than the number it produced -- a rule that
     * fires on every call is visible as such the moment you look at a second
     * one, and a score nobody can take apart is a score nobody can check.
     *
     * A logic with no number of its own is a FLAG, not a zero: it gets the
     * word rather than a bar, because drawing "fired" as an empty bar next to
     * "scored 40" would read as "scored nothing", which is a different claim.
     */
    function logicsSection(n) {
      var rows = logicsOf(n.call_id);
      if (!rows.length) return "";
      return "<section><h4>" + esc(T("logic.applied")) + "</h4>" +
        '<div class="logics">' + rows.map(function (row) {
          var scored = row.score !== null && row.score !== undefined;
          var paint = scored ? scoreColor(row.score) : null;
          var width = scored ? scoreFraction(row.score) * 100 : 0;
          return '<div class="logic">' +
            '<div class="lgh"><span class="lgn"><bdi>' + esc(row.name) +
            "</bdi></span>" +
            (scored
              ? '<span class="lgv">' +
                esc(String(Math.round(row.score * 10) / 10)) + "</span>"
              : '<span class="lgflag">' + esc(T("logic.fired")) + "</span>") +
            "</div>" +
            (scored
              ? '<div class="lgbar"><span style="width:' + width.toFixed(1) +
                "%;background:" + paint.bg + '"></span></div>'
              : "") +
            ((row.fields || []).length
              ? '<div class="lgf">' + row.fields.map(function (f) {
                  return "<span><bdi>" + esc(f.label) + "</bdi>: <bdi>" +
                    esc(f.value) + "</bdi></span>";
                }).join("") + "</div>"
              : "") +
            "</div>";
        }).join("") + "</div>" +
        '<div class="more" style="padding-top:6px">' +
        esc(T("logic.scale", { max: SCALE_MAX })) + "</div></section>";
    }

    /* One call's score, its own explanation, and -- because a call's number is
     * what tree numbers are folded from -- the tree it feeds. */
    function callScoreSection(n) {
      var state = scoreState(n.call_id);
      if (state === "none") return "";
      var value = callScore(n.call_id);
      var badge;
      if (state === "scored") {
        var paint = scoreColor(value);
        badge = '<span class="tscore big" style="background:' + paint.bg +
          ";color:" + paint.fg + '">' +
          esc(T("score.badge", { score: Math.round(value * 10) / 10 })) + "</span>";
      } else {
        badge = '<span class="tscore ' + (state === "error" ? "errored" : "unscored") +
          '">' + esc(T(state === "error" ? "score.errored" : "score.unscored")) +
          "</span>";
      }
      var why = state === "scored"
        ? T("score.why.call", { score: Math.round(value * 10) / 10, max: SCALE_MAX })
        : T(state === "error" ? "score.t.callError" : "score.why.callNone");
      var said = reasonsHtml(n.call_id);
      return "<section><h4>" + esc(T("insp.score")) + "</h4>" + badge +
        '<div class="why" style="margin-top:7px">' + esc(why) + "</div>" +
        (said || (state === "scored"
          ? '<div class="more" style="padding:6px 0 0">' +
            esc(T("score.why.noReasons")) + "</div>"
          : "")) +
        "</section>";
    }

    /* What was said on this call, as the conversation it was.
     *
     * It lives here, in the call's own details, rather than in a view of its
     * own: a transcript is only ever *about* one call, and a tab that made you
     * pick the call a second time was asking twice for the same answer.
     *
     * The layout is the one everybody already reads -- bubbles, sides, the
     * time tucked under the last line. What it borrows is the shape, never the
     * claim: a side is named for the party ONLY where the service said its
     * channels are the parties (`party` on the segment, from
     * `response.speaker_parties`); everywhere else it stays the engine's own
     * label, because mapping a diarisation id onto the caller or the receiver
     * is a guess, and a guess about who said what is the worst kind.
     *
     * The times are wall clock -- the call's own start plus the offset the
     * engine measured -- so a turn can be lined up against everything else on
     * the page, which is in wall clock too. The offset is not lost: it is in
     * the tooltip, which is where the thing that was actually measured
     * belongs.
     */
    function transcriptSection(n, run) {
      var whole = transcriptOf(n.call_id);
      var found = pickSpeech(whole);
      var failed = speechErrors[n.call_id];
      if (!hasSpeech() && !found && !canFetchSpeech()) return "";

      // Which call these words are from, wherever a run of calls was merged
      // into one arrow. Without it the heading would sit above one
      // conversation while the picture showed several, and there would be
      // nothing on screen saying which one you are reading.
      var place = "";
      if (run && run.length > 1) {
        for (var i = 0; i < run.length; i++) {
          if (run[i].call_id === n.call_id) {
            place = " " + T("run.of", { index: i + 1, count: run.length });
            break;
          }
        }
      }
      var head = "<section><h4>" + esc(T("insp.transcript") + place) + "</h4>";
      if (!found) {
        return head +
          '<div class="more">' +
          esc(failed ? T("speech.failed", { reason: failed })
                     : T("insp.noTranscript")) + "</div>" +
          (canFetchSpeech()
            ? '<button type="button" class="sp-load" data-load-speech="' +
              esc(n.call_id) + '">' + esc(T("speech.load")) + "</button>"
            : '<div class="more">' + esc(T("speech.offline")) + "</div>") +
          "</section>";
      }

      var segments = found.segments || [];
      var meta = [T("speech.segments", { count: segments.length })];
      if (found.language) meta.push(T("speech.language", { language: found.language }));
      if (found.engine) meta.push(T("speech.engine", { engine: found.engine }));
      // The call id, whenever this call is one of several drawn as one. Every
      // other view calls a merged run by the pair of numbers, so the id is the
      // only thing that says which of them is on screen.
      if (run && run.length > 1) meta.push("#" + n.call_id);

      var sides = Object.create(null), next = 0, previous = null;
      var bubbles = segments.map(function (s) {
        // Who this turn belongs to. Where the service's channels ARE the
        // call's two sides -- and it is the config that says so, never a
        // guess here -- the turn is named for the party, using the same
        // three-step preference every other view uses: the directory's card,
        // else the CDR's own identification, else the number. Everywhere else
        // it stays the engine's label, unresolved and unclaimed.
        var party = partyOf(n, s);
        var who = party ? party.title : (s.speaker || "");
        var seat = party ? party.seat : who;
        if (!(seat in sides)) sides[seat] = next++;
        var lane = party ? party.seat : sides[seat] % 2;
        // The label is written once per run, the way a group chat does it --
        // repeating it on every consecutive turn is noise, dropping it
        // entirely would leave the side making a claim on its own.
        var opening = seat !== previous;
        previous = seat;
        return '<div class="bub side-' + lane + '">' +
          (opening && who
            ? '<div class="who" title="' +
              esc(party ? party.hint
                        : T("speech.speaker", { speaker: s.speaker || "" })) +
              '"><bdi>' + esc(who) + "</bdi></div>"
            : "") +
          // Only where the service gave one. A turn from a shape that carries
          // no times would otherwise read "0:00", which is a measurement, and
          // one nobody made -- see engine/transcripts.py.
          (s.start === null || s.start === undefined
            ? ""
            : '<span class="at" dir="ltr" title="' +
              esc(T("speech.at.t", { offset: offset(s.start) })) + '">' +
              esc(clock(n.start + s.start)) + "</span>") +
          '<span class="tx"><bdi>' + esc(s.text) + "</bdi></span></div>";
      }).join("");

      return head + languageSwitch(whole, found) +
        '<div class="chat-meta">' + esc(meta.join(" · ")) + "</div>" +
        '<div class="chat">' + bubbles + "</div></section>";
    }

    /* Which side of THIS call a turn belongs to, or null where nothing said.
     *
     * `party` is set only from `response.speaker_parties` -- a statement by
     * whoever configured the service that its channels are the call's two
     * sides. Without it this returns null and the view falls back to the
     * engine's own label, which is the honest thing to draw.
     *
     * The seat is the party rather than the label, so the caller is always on
     * the same side of the conversation and the two bubbles cannot swap
     * places between one call and the next. */
    function partyOf(n, s) {
      if (!s || !s.party) return null;
      var caller = s.party === "caller";
      if (!caller && s.party !== "receiver") return null;
      var number = caller ? n.caller : n.receiver;
      var ident = caller ? n.caller_name : n.receiver_name;
      var shown = displayFor(number, ident) || number;
      return {
        seat: caller ? 0 : 1,
        title: shown,
        // The number always, because a name is a lookup and a number is the
        // record -- and the engine's own label, so nothing is hidden by
        // resolving it.
        hint: T("speech.party", {
          side: T(caller ? "speech.caller" : "speech.receiver"),
          number: number || "?",
          speaker: s.speaker || "?"
        })
      };
    }

    /* The language switch, drawn only where there is a choice to make.
     *
     * One button per language the service answered in, the chosen one pressed.
     * It sets the page's preference rather than this call's, so the next call
     * opens in the same language -- see `speechLang`. */
    function languageSwitch(whole, showing) {
      var all = versionsOf(whole);
      if (all.length < 2) return "";
      return '<div class="langs2" role="group" aria-label="' +
        esc(T("speech.langs")) + '">' +
        all.map(function (v) {
          var on = showing && v.language === showing.language;
          return '<button type="button" data-speech-lang="' + esc(v.language) +
            '" aria-pressed="' + (on ? "true" : "false") + '"><bdi>' +
            esc(v.label || v.language) + "</bdi></button>";
        }).join("") + "</div>";
    }

    /* -- one tab per call in a merged run ---------------------------------
     *
     * The graph collapses a run of calls between the same two numbers into one
     * arrow, and it has to: three lines between the same two boxes are not a
     * picture anybody can read. But a run is not one long call. Each of its
     * calls was scored on its own and each has its own transcript, and merging
     * them on screen would leave a reader with one number and one conversation
     * standing in for several -- which is the same failure as reporting two
     * events as one finding, only quieter.
     *
     * So the merge is drawn as a merge, and taken apart here: a tab per call,
     * carrying the time it started and what it scored, and the whole panel
     * below -- the times, the score, the logics, the words -- is about the one
     * that is open. The arrow keeps the highest score in the run (see
     * `bundleScore`), and these tabs are where the rest of them are.
     */
    function callTabsHtml(n, run) {
      if (run.length < 2) return "";
      var tabs = run.map(function (c, i) {
        var state = scoreState(c.call_id);
        var value = callScore(c.call_id);
        var mark, style = "";
        if (state === "scored") {
          var paint = scoreColor(value);
          style = ' style="--sc:' + paint.bg + ";--scf:" + paint.fg + '"';
          mark = esc(String(Math.round(value * 10) / 10));
        } else if (state === "none") {
          mark = "";
        } else {
          // Asked and no opinion, or nobody asked because the request fell
          // over: two states, two colours, neither of them on the ramp.
          style = ' style="--stc:' + stateColor(state) + '"';
          mark = "–";
        }
        var why = state === "scored"
          ? T("score.t.call", { score: Math.round(value * 10) / 10, max: SCALE_MAX })
          : state === "error" ? T("score.t.callError")
          : state === "unscored" ? T("score.t.callUnscored") : "";
        return '<button type="button" role="tab" class="ctab ' + state +
          (c.call_id === n.call_id ? " on" : "") + '"' + style +
          ' aria-selected="' + (c.call_id === n.call_id) + '"' +
          ' data-tab-call="' + esc(c.call_id) + '" title="' +
          esc(T("run.tab.t", { index: i + 1, count: run.length,
                               time: clock(c.start), id: c.call_id }) +
              (why ? " " + why : "")) + '">' +
          '<span class="cti">' + esc(String(i + 1)) + "</span>" +
          '<span class="ctt" dir="ltr">' + esc(clock(c.start)) + "</span>" +
          (mark ? '<span class="ctv">' + mark + "</span>" : "") +
          "</button>";
      }).join("");
      return "<section><h4>" + esc(T("run.title", { count: run.length })) +
        "</h4>" +
        '<div class="ctabs" role="tablist">' + tabs + "</div>" +
        '<div class="more">' + esc(T(SCORES ? "run.note" : "run.noteNoScores")) +
        "</div></section>";
    }

    function inspectCall(n) {
      var parent = parentOf[n.__vid];
      var gap = parent ? gapOf(parent, n, down) : null;
      var tree = treeByKey[n.__tree];
      var run = runOf(n);
      var out =
        "<section>" + ticketHtml(n.caller, n.caller_name, false) +
        '<div style="text-align:center;color:var(--muted);font-size:15px;' +
        'margin:3px 0">' + esc(T("arrow")) + "</div>" +
        ticketHtml(n.receiver, n.receiver_name, false) + "</section>" +
        callTabsHtml(n, run) +
        "<section><h4>" + esc(T("insp.when")) + "</h4>" +
        row(T("tip.start"), '<bdi dir="ltr">' + esc(day(n.start) + " " + clock(n.start)) + "</bdi>") +
        row(T("tip.end"), '<bdi dir="ltr">' + esc(clock(n.end)) + "</bdi>") +
        row(T("tip.duration"), esc(dur(n.duration_sec))) +
        row(T("tip.layer"), esc(String(n.layer))) +
        (gap === null ? "" : row(T("tip.gapToParent"),
          esc(gap < 0 ? T("tip.overlapValue", { gap: dur(-gap) }) : dur(gap)))) +
        // Only where there are no tabs above already saying it -- the strip is
        // the louder answer to the same question.
        (n.repeat_count > 1 && run.length < 2
          ? row(T("tip.thisPair"), esc(T("tip.thisPair.v",
              { index: n.repeat_index, count: n.repeat_count })))
          : "") +
        (n.truncated ? row(T("tip.truncated"), esc(T("tip.truncated.v"))) : "") +
        row(T("tip.callId"), '<bdi dir="ltr">' + esc(n.call_id) + "</bdi>") +
        (n.also_links_to && n.also_links_to.length
          ? row(T("tip.alsoLinks"), n.also_links_to.map(function (id) {
              return '<button type="button" class="xchip" data-go-call="' +
                esc(id) + '">#' + esc(id) + "</button>";
            }).join(" "))
          : "") +
        "</section>" +
        callScoreSection(n) +
        logicsSection(n) +
        transcriptSection(n, run) +
        (tree
          ? "<section><h4>" + esc(T("insp.tree")) + "</h4>" +
            '<button type="button" class="tact" data-go-tree="' + esc(tree.__key) +
            '">' + esc(T("tcap.tree", { index: tree.__index })) + "</button> " +
            '<button type="button" class="tact" data-focus-tree="' + esc(tree.__key) +
            '">' + esc(T("tree.focus")) + "</button></section>"
          : "");
      return { kind: T("insp.kind.call"), body: out };
    }

    function inspectParty(num, treeKey) {
      var placed = 0, received = 0, talk = 0, first = null, last = null;
      var trees = Object.create(null), ident = "";
      flat.forEach(function (n) {
        var mine = n.caller === num || n.receiver === num;
        if (!mine) return;
        if (n.caller === num) { placed += 1; ident = ident || n.caller_name; }
        if (n.receiver === num) { received += 1; ident = ident || n.receiver_name; }
        talk += n.duration_sec || 0;
        if (first === null || n.start < first) first = n.start;
        if (last === null || n.end > last) last = n.end;
        trees[n.__tree] = 1;
      });
      var out =
        "<section>" + ticketHtml(num, ident, true) + "</section>" +
        "<section><h4>" + esc(T("insp.activity")) + "</h4>" +
        row(T("tip.placed"), String(placed)) +
        row(T("tip.received"), String(received)) +
        row(T("tip.totalTalk"), esc(dur(talk))) +
        (first === null ? "" : row(T("tip.first"),
          '<bdi dir="ltr">' + esc(day(first) + " " + clock(first)) + "</bdi>")) +
        (last === null ? "" : row(T("tip.last"),
          '<bdi dir="ltr">' + esc(clock(last)) + "</bdi>")) +
        row(T("insp.inTrees"), String(Object.keys(trees).length)) +
        "</section>" +
        (treeKey && treeByKey[treeKey]
          ? "<section><h4>" + esc(T("insp.tree")) + "</h4>" +
            '<button type="button" class="tact" data-go-tree="' + esc(treeKey) +
            '">' + esc(T("tcap.tree", { index: treeByKey[treeKey].__index })) +
            "</button></section>"
          : "");
      return { kind: T("insp.kind.party"), body: out };
    }

    function inspectTree(t) {
      if (!t) return { kind: T("insp.kind.tree"), body: "" };
      var score = t.__score;
      var out =
        "<section><h4>" + esc(T("tcap.tree", { index: t.__index })) + "</h4>" +
        row(T("insp.calls"), String(t.calls)) +
        row(T("insp.tiers"), String(t.layers + 1)) +
        row(T("insp.width"), String(t.width)) +
        row(T("insp.roots"), String(t.root_count)) +
        (t.cross_links ? row(T("stat.crossLinks"), String(t.cross_links)) : "") +
        row(T("lin.pair"), '<bdi dir="ltr">' + esc(t.__seed || "") + "</bdi>") +
        '<button type="button" class="tact" style="margin-top:8px" ' +
        'data-focus-tree="' + esc(t.__key) + '">' +
        esc(focus === t.__key ? T("tree.showAll") : T("insp.goTree")) +
        "</button></section>" +
        (SCORES
          ? "<section><h4>" + esc(T("insp.why")) + "</h4>" +
            scoreBadge(t) + treeWhyHtml(score) + contributorsHtml(score) +
            "</section>"
          : "");
      return { kind: T("insp.kind.tree"), body: out };
    }

    function renderInspector() {
      var box = $(".insp");
      if (!inspectorOn) { box.classList.add("hidden"); return; }
      var body = box.querySelector(".insp-b");
      var what = box.querySelector(".what");

      if (!selection) {
        what.textContent = "";
        delete body.dataset.kind;
        delete body.dataset.subject;
        body.innerHTML = '<p class="insp-idle">' + esc(T("insp.idle")) + "</p>";
        return;
      }
      var shown;
      // What the panel is about, in the DOM rather than only in the prose it
      // renders: a host, a test or an assistive reader can ask what is being
      // shown without parsing a translated label out of it.
      body.dataset.kind = selection.kind;
      body.dataset.subject =
        selection.kind === "pair" ? selection.call
        : selection.kind === "number" ? selection.num
        : selection.key;

      if (selection.kind === "pair") {
        var n = byId[selection.call];
        shown = n ? inspectCall(n) : null;
      } else if (selection.kind === "number") {
        shown = inspectParty(selection.num, selection.tree);
      } else {
        shown = inspectTree(treeByKey[selection.key]);
      }
      if (!shown) {
        // The selection outlived the thing it pointed at, which happens when a
        // live build republishes a forest. Say nothing rather than something
        // wrong.
        what.textContent = "";
        body.innerHTML = '<p class="insp-idle">' + esc(T("insp.idle")) + "</p>";
        return;
      }
      what.textContent = shown.kind;
      body.innerHTML = shown.body;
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
      var same = selection && selection.kind === "pair" && selection.key === key &&
                 selection.call === n.call_id;
      selection = same
        ? null
        // The call id is kept as well as the pair: the highlight is about the
        // relationship (every call between them), but the inspector is about
        // the call you actually clicked -- its time, its gap, its transcript.
        : { kind: "pair", key: key, a: n.caller, b: n.receiver, call: n.call_id };
      if (selection) revealInTree(n.__vid);
      applyHighlight();
    }

    function pickTree(key) {
      var same = selection && selection.kind === "tree" && selection.key === key;
      selection = same ? null : { kind: "tree", key: key };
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
    function bindDrag(g, r, svg, w, h, treeKey, relayout, layoutKey) {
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
          moved[layoutKey + "|" + treeKey + "|" + r.num] = { dx: r.dx, dy: r.dy };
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
      var shut = !!folded[t.__key];
      el.innerHTML =
        '<button class="fold" aria-expanded="' + String(!shut) + '" title="' +
        esc(T(shut ? "tree.unfold" : "tree.fold")) + '">' + (shut ? "+" : "−") +
        "</button>" +
        '<span class="cap-text"><b>' + esc(T("tcap.tree", { index: t.__index })) +
        "</b> · " + esc(bits.join(" · ")) + scoreBadge(t) + "</span>" +
        '<button class="tact x-focus" title="' + esc(T("tree.focus.t")) + '">' +
        esc(focus === t.__key ? T("tree.showAll") : T("tree.focus")) + "</button>";
      el.querySelector(".cap-text").title = t.root_count > 1
        ? T("tcap.t.many", { count: t.root_count })
        : T("tcap.t.one");
      if (SCORES) {
        var s = t.__score;
        var scored = s && s.score !== null && s.score !== undefined;
        // The rail carries the colour the badge does, so a column of captions
        // reads as a ranking at a glance without reading any of the numbers.
        if (scored) el.style.borderInlineStartColor = scoreColor(s.score).bg;
        else el.classList.add(s && s.state === "error" ? "errored" : "unscored");
      }
      return el;
    }

    /* One tree, with its caption as the handle. The caption is three controls
     * in one line -- fold, select, focus -- because a forest of forty trees is
     * unreadable until you can put thirty-nine of them away, and the place a
     * reader reaches for is the heading of the one they are looking at. */
    function treeSection(t) {
      var section = document.createElement("div");
      section.className = "tsec" + (folded[t.__key] ? " folded" : "");
      section.dataset.tree = t.__key;
      var cap = treeCaption(t);
      cap.querySelector(".fold").addEventListener("click", function (e) {
        e.stopPropagation();
        folded[t.__key] = !folded[t.__key];
        section.classList.toggle("folded", !!folded[t.__key]);
        this.textContent = folded[t.__key] ? "+" : "−";
        this.setAttribute("aria-expanded", String(!folded[t.__key]));
        this.title = T(folded[t.__key] ? "tree.unfold" : "tree.fold");
      });
      cap.querySelector(".x-focus").addEventListener("click", function (e) {
        e.stopPropagation();
        setFocus(t.__key);
      });
      cap.querySelector(".cap-text").addEventListener("click", function () {
        pickTree(t.__key);
      });
      section.appendChild(cap);
      return section;
    }

    /* Spelled out one branch per aggregate, rather than building the key by
     * concatenation, so all three appear as literals and stay covered by the
     * guard that fails the build on a key present in one language and missing
     * from the other. A computed key is invisible to that guard -- and to the
     * guard's own regex, which reads this file as text, comments included --
     * so a half-translation would ship in silence. */
    function aggregateWord() {
      var how = SCORES && SCORES.aggregate;
      if (how === "max") return T("score.how.max");
      if (how === "sum") return T("score.how.sum");
      return T("score.how.mean");
    }

    /* The score, as a pill. Empty string when this build has no scores at all,
     * so a caption on an unscored build is byte-for-byte what it always was. */
    function scoreBadge(t) {
      if (!SCORES) return "";
      var s = t.__score;
      if (!s || s.score === null || s.score === undefined) {
        // "Nobody judged this" and "the lookup fell over" are different facts
        // and get different badges. Reading an outage as a dull tree is the
        // failure this distinction exists to prevent.
        if (s && s.state === "error") {
          return '<span class="tscore errored" title="' +
            esc(T("score.t.treeError", { count: s.failed_calls })) + '">' +
            esc(T("score.errored")) + "</span>";
        }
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
      var trees = SCORES.trees || [];
      var broke = trees.filter(function (s) { return s.state === "error"; }).length;
      var unscored = trees.filter(function (s) {
        return (s.score === null || s.score === undefined) && s.state !== "error";
      }).length;
      var notes = "";
      if (SCORES.error) {
        notes += '<div class="snote">' +
          esc(T("score.failed", { reason: SCORES.error })) + "</div>";
      }
      if (broke) {
        notes += '<div class="snote">' +
          esc(T("score.brokeTrees", { count: broke })) + "</div>";
      }
      if (unscored) {
        // Where the unscored trees sit is a fact about the ORDER, so it is
        // only true while the score is what the order is made of.
        notes += '<div class="snote">' +
          esc(T(sortBy === "time" ? "score.partial.time" : "score.partial",
                { count: unscored })) + "</div>";
      }
      // A gradient with no key is decoration, and the two off-ramp colours
      // need naming most of all: they are the ones a reader has no way to
      // guess at, and one of them means the tool failed rather than the tree.
      el.innerHTML =
        '<div class="slegend"><span>' +
        esc(T(sortBy === "time" ? "score.legend.time" : "score.legend")) + "</span>" +
        '<span class="lend">' + esc(String(SCALE_MIN)) + "</span>" +
        '<span class="sramp" style="background:' + rampCss() + '"></span>' +
        '<span class="lend">' + esc(String(SCALE_MAX)) + "</span>" +
        '<span class="item"><span class="sw" style="background:' +
        esc(SCORE_COLORS.unscored) + '"></span>' +
        esc(T("score.legend.unscored")) + "</span>" +
        (broke
          ? '<span class="item"><span class="sw" style="background:' +
            esc(SCORE_COLORS.error) + '"></span>' +
            esc(T("score.legend.errored")) + "</span>"
          : "") +
        "</div>" + notes;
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
        // displayFor, not the raw identification: where a directory has a
        // better name for this party, every view gets it at once.
        partyHtml(n.caller, displayFor(n.caller, n.caller_name)) +
        '<span class="arr">' + T("arrow") + "</span>" +
        partyHtml(n.receiver, displayFor(n.receiver, n.receiver_name)) +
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
        var trees = visibleTrees(f);
        if (!trees.length) {
          box.innerHTML = '<div class="empty">' + esc(T("empty.noCalls")) + "</div>";
        } else {
          trees.forEach(function (t) {
            var section = treeSection(t);
            var ul = document.createElement("ul");
            t.roots.forEach(function (r) { ul.appendChild(treeLi(r)); });
            section.appendChild(ul);
            box.appendChild(section);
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
    //
    // Not constants, because the same layout draws two sizes of node -- the
    // chip and the identity ticket. `setGraphMetrics` picks the set before
    // anything is measured, and everything downstream (the column pitch, the
    // edge endpoints, the drag clamp) reads whichever is current. Rendering is
    // synchronous and a view switch re-renders, so a drag handler bound in one
    // mode never runs against the other's numbers.
    var NODE_W = 176, NODE_H = 30, DX = 262, DY = 38, PAD = 12;

    function setGraphMetrics(big) {
      NODE_W = big ? 268 : 176;
      NODE_H = big ? 92 : 30;
      DX = big ? 380 : 262;
      DY = big ? 112 : 38;
      PAD = big ? 16 : 12;
    }

    function svgEl(name, attrs) {
      var el = document.createElementNS(SVGNS, name);
      for (var k in attrs) el.setAttribute(k, attrs[k]);
      return el;
    }

    /* -- a party, drawn two sizes ------------------------------------------
     *
     * The same node in the same layout, at the size the question needs. The
     * chip is for reading a shape: a dot for the layer, a short name, a
     * number, and enough of them on screen at once to see how the calls run.
     * The ticket is for reading a person: the face big enough to recognise,
     * the name at a size you do not lean in for, the context line, the tags,
     * and how much they talked. Same graph, same edges, same drag -- the
     * difference is only how much of the card is drawn.
     *
     * Both are SVG rather than HTML in a foreignObject, because the whole
     * drawing is one coordinate system that pans, zooms and drags as a unit;
     * a foreignObject would put half the node outside it.
     */
    function svgText(attrs, content) {
      var el = svgEl("text", attrs);
      el.textContent = content;
      return el;
    }

    /* A photo, clipped round, or the initials on a disc of the layer's colour.
     * The disc is what keeps the depth readable: the picture replaces the dot,
     * and the dot was carrying the layer, so the layer moves to the ring
     * around it rather than being dropped for a portrait. */
    function drawFace(g, r, cx, cy, radius) {
      g.appendChild(svgEl("circle", {
        "class": "gdot " + layClass(r.depth), cx: cx, cy: cy, r: radius
      }));
      var card = cardOf(r.num);
      if (card && card.photo) {
        var side = radius * 2 - 3;
        var face = svgEl("image", {
          x: cx - side / 2, y: cy - side / 2, width: side, height: side,
          preserveAspectRatio: "xMidYMid slice",
          // Rounded where the browser can; a square portrait on a coloured
          // disc where it cannot, which still reads as a face.
          style: "clip-path:inset(0 round 50%)"
        });
        face.setAttribute("href", card.photo);
        // Older renderers only know the xlink spelling, and an SVG in a
        // sandboxed frame is exactly where an old renderer turns up.
        face.setAttributeNS(
          "http://www.w3.org/1999/xlink", "xlink:href", card.photo
        );
        g.appendChild(face);
      } else if (radius >= 14) {
        // Only the big node writes initials: at chip size the disc is 9px and
        // two letters in it would be a smudge.
        g.appendChild(svgText({
          "class": "ginit", x: cx, y: cy + radius * 0.36,
          "text-anchor": "middle"
        }, initialsOf(displayFor(r.num, r.ident), r.num)));
      }
    }

    function drawChip(g, r) {
      var x = r.bx, y = r.by;
      g.appendChild(svgEl("rect", {
        "class": "gbox", x: x, y: y, width: NODE_W, height: NODE_H
      }));
      // Inside the box, the dot leads and the text follows it -- which means
      // the right-hand edge when the page reads right to left.
      var dotX = RTL ? x + NODE_W - 13 : x + 13;
      var textX = RTL ? x + NODE_W - 24 : x + 24;
      var card = cardOf(r.num);
      drawFace(g, r, dotX, y + NODE_H / 2, card && card.photo ? 9.5 : 4.5);

      /* The identification leads and the number rides below it. With no
       * identification the number is the only line, so it takes the lead style
       * and centres rather than sitting where a second line would.
       *
       * Both hang off textX, but they ask for it differently, because
       * text-anchor is resolved in the TEXT's own direction and these two do
       * not share one: the number is pinned LTR (digits and a "+"), while an
       * identification is prose and follows the page. For the identification
       * "start" IS the leading edge in either direction; for the number,
       * reaching a right-hand edge is spelled "end".
       *
       * Getting this wrong does not nudge a label -- it anchors it by the far
       * edge and runs it back out of the box. */
      if (r.ident) {
        var identRtl = isRtlText(r.ident);
        g.appendChild(svgText({
          "class": "glabel", x: textX, y: y + 12,
          "text-anchor": anchorFor(identRtl),
          direction: identRtl ? "rtl" : "ltr"
        }, shortIdent(r.ident)));   // the node tip has it in full
      }
      g.appendChild(svgText({
        "class": r.ident ? "gsub" : "glabel", x: textX,
        y: y + (r.ident ? 24 : 20), "text-anchor": anchorFor(false)
      }, r.num));
    }

    /* The same party as a card you could hand someone. Every line is optional
     * except the number: a party a directory knew nothing about still gets a
     * ticket, it just has less on it -- which is itself worth seeing next to
     * one that has everything. */
    function drawTicket(g, r) {
      var x = r.bx, y = r.by;
      var card = cardOf(r.num);
      var name = displayFor(r.num, r.ident);
      g.appendChild(svgEl("rect", {
        "class": "gbox gticket", x: x, y: y, width: NODE_W, height: NODE_H
      }));

      var faceR = 27;
      var faceX = RTL ? x + NODE_W - 16 - faceR : x + 16 + faceR;
      drawFace(g, r, faceX, y + 34, faceR);

      var textX = RTL ? x + NODE_W - 16 - faceR * 2 - 12
                      : x + 16 + faceR * 2 + 12;
      var line = y + 26;

      if (name) {
        var nameRtl = isRtlText(name);
        g.appendChild(svgText({
          "class": "gname", x: textX, y: line,
          "text-anchor": anchorFor(nameRtl),
          direction: nameRtl ? "rtl" : "ltr"
        }, shortIdent(name)));
        line += 17;
      }
      if (card && card.subtitle) {
        var subRtl = isRtlText(card.subtitle);
        g.appendChild(svgText({
          "class": "grole", x: textX, y: line,
          "text-anchor": anchorFor(subRtl),
          direction: subRtl ? "rtl" : "ltr"
        }, shortIdent(card.subtitle)));
        line += 15;
      }
      // The number always appears, at the size it deserves: it is what
      // everything else in the tool is keyed by, and what gets copied into the
      // next query. Without a name it IS the headline.
      g.appendChild(svgText({
        "class": name ? "gsub" : "gname", x: textX, y: line,
        "text-anchor": anchorFor(false)
      }, r.num));
      line += 16;

      // How much this party talked, which is the one fact the graph itself
      // cannot show from a distance.
      g.appendChild(svgText({
        "class": "gcount", x: textX, y: line, "text-anchor": anchorFor(RTL)
      }, T("cards.traffic", { placed: r.out, received: r["in"] })));

      // Tags along the foot, as many as fit -- they are the shortest true
      // thing a directory says about somebody.
      var tags = (card && card.tags) || [];
      var tagX = RTL ? x + NODE_W - 16 : x + 16;
      for (var i = 0; i < tags.length && i < 3; i++) {
        var text = shortIdent(tags[i]);
        var width = Math.min(text.length * 6.2 + 14, 96);
        var left = RTL ? tagX - width : tagX;
        g.appendChild(svgEl("rect", {
          "class": "gtag", x: left, y: y + NODE_H - 22, width: width, height: 15
        }));
        var tagRtl = isRtlText(text);
        g.appendChild(svgText({
          "class": "gtagt", x: left + width / 2, y: y + NODE_H - 11,
          "text-anchor": "middle", direction: tagRtl ? "rtl" : "ltr"
        }, text));
        tagX = RTL ? tagX - width - 5 : tagX + width + 5;
        if ((RTL ? x + NODE_W - tagX : tagX - x) > NODE_W - 40) break;
      }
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

    function renderGraph() { renderGraphView(false); }
    function renderCards() { renderGraphView(true); }

    function renderGraphView(big) {
      setGraphMetrics(big);
      panel.innerHTML = "";
      data.forests.forEach(function (f) {
        var box = document.createElement("div");
        box.className = "gcanvas";
        if (!visibleTrees(f).length) {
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
            var near = down ? n.caller : n.receiver;
            var far = pivotOf(n, down);
            touch(near, displayFor(near, down ? n.caller_name : n.receiver_name),
                  n.layer);
            touch(far, displayFor(far, down ? n.receiver_name : n.caller_name),
                  n.layer + 1);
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
        // view lists them -- switching tabs must not reshuffle the page. And
        // filtered by the focus for the same reason: a focused tree is focused
        // in every view or the tabs disagree about what you are looking at.
        var ranked = visibleTrees(f);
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
            // Keyed by MODE as well as tree and number: the two node sizes
            // have different geometry, so a position dragged into place around
            // a 268px ticket is not the position that reads well around a
            // 176px chip.
            var at = moved[(big ? "cards|" : "graph|") + treeKey + "|" + r.num];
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
              // Which tree drew it. The nodes have carried this all along; the
              // edges need it for the same reason, now that a selection is
              // confined to one tree and something has to be able to check it.
              "data-tree": treeKey,
              // every call this edge stands for, so highlighting a pair or a
              // track lights the bundle when ANY of them is in it
              "data-vids": bd.calls.map(function (c) { return c.__vid; }).join(","),
              "data-text": bd.calls.map(textKey).join(" ")
            });
            // The route itself, in the colour of what it scored. A bundle
            // folds its calls the way a tree folds its own.
            if (SCORES) {
              var edgeScore = bundleScore(bd.calls);
              if (edgeScore !== null) {
                g.classList.add("scored");
                g.style.setProperty("--ec", scoreColor(edgeScore).bg);
              } else if (bd.calls.some(function (c) {
                return scoreState(c.call_id) === "error";
              })) {
                // Not one call in this bundle came back, and at least one of
                // them was in a request that failed. That is a fault, not a
                // finding, and it gets the fault's colour.
                g.classList.add("errored");
              } else {
                g.classList.add("unscored");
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
            var r = b.nodes[k];
            var g = svgEl("g", {
              "class": "gnode", "data-node": r.num, "data-tree": treeKey,
              "data-text": (r.num + " " + r.ident).toLowerCase()
            });
            // Shapes stay at the grid position; dragging moves the whole group,
            // so nothing has to be re-measured to redraw it.
            if (r.dx || r.dy) {
              g.setAttribute("transform", "translate(" + r.dx + "," + r.dy + ")");
            }
            (big ? drawTicket : drawChip)(g, r);
            bindNodeTip(g, r);
            // selection lives in bindDrag too -- see the note there
            bindDrag(g, r, s, w, h, treeKey, relayout, big ? "cards" : "graph");
            s.appendChild(g);
          });
        });

        // Two nested boxes, because a transform does not change layout: the
        // outer one carries the SCALED size so the scroller knows how far it
        // can go, the inner one carries the transform at the drawing's own
        // size. One without the other gives you either a clipped forest or a
        // scrollbar that scrolls past the end of it.
        var wrap = document.createElement("div");
        wrap.className = "gwrap";
        wrap.dataset.width = String(w);
        wrap.style.width = Math.round(w * zoom) + "px";
        wrap.style.height = Math.round(h * zoom) + "px";
        var scaled = document.createElement("div");
        scaled.className = "gscale";
        scaled.style.width = w + "px";
        scaled.style.height = h + "px";
        if (zoom !== 1) scaled.style.transform = "scale(" + zoom + ")";
        scaled.appendChild(s);
        wrap.appendChild(scaled);
        box.appendChild(wrap);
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
        if (!visibleTrees(f).length) {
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
        visibleTrees(f).forEach(function (t) {
          treeNodes(t).forEach(function (n) {
            var row = document.createElement("div");
            row.className = "trow";
            row.dataset.text = textKey(n);
            row.dataset.vid = n.__vid;
            var label = document.createElement("div");
            label.className = "tlabel";
            label.style.paddingInlineStart = n.layer * 12 + "px";
            label.innerHTML = pairHtml(
              n.caller, displayFor(n.caller, n.caller_name),
              n.receiver, displayFor(n.receiver, n.receiver_name));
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
      var state = scoreState(n.call_id);
      if (state === "none") return "";
      if (state === "error") {
        return '<td class="n"><span class="tscore errored" title="' +
          esc(T("score.t.callError")) + '">!</span></td>';
      }
      if (state === "unscored") return '<td class="n">—</td>';
      var value = callScore(n.call_id);
      var paint = scoreColor(value);
      return '<td class="n"><span class="tscore" style="background:' + paint.bg +
        ";color:" + paint.fg + '">' + esc(String(Math.round(value * 10) / 10)) +
        "</span></td>";
    }

    /* Offsets from the start of the call, as mm:ss -- the form a reader can
     * check against an audio player. Never a wall clock: the engine measured
     * from the beginning of the recording, and pretending otherwise would put
     * a precise-looking timestamp on an assumption. */
    function offset(seconds) {
      var whole = Math.max(0, Math.round(seconds || 0));
      return Math.floor(whole / 60) + ":" + pad(whole % 60);
    }

    /* -- analysis ----------------------------------------------------------
     *
     * The other views answer "what happened". This one answers "which part of
     * it should I open first", which is a different question and needs
     * different shapes: who carried the traffic, when it happened, how tightly
     * the calls followed one another, which trees are worth the time.
     *
     * Five rules run through every chart here, and each of them is the fix for
     * a specific way charts go wrong:
     *
     *   - **One hue unless the series ARE the subject.** Colouring bars by
     *     their own value re-encodes the length as a hue and spends the only
     *     free channel on something the bar already says. Exactly one chart
     *     below has two colours, because exactly one has two series.
     *   - **Thin marks, hairline baseline, air in every slot.** A bar never
     *     fills its band; the leftover is the breathing room.
     *   - **The gap is the separator, never a stroke.** 2px of surface between
     *     touching segments -- a border would add ink that is not data.
     *   - **Labels are selective.** A number on every mark goes unread; the
     *     extreme is labelled, the rest is in the hover and in the table.
     *   - **Text never wears the data's colour.** Identity comes from the
     *     coloured mark beside the label, never from tinting the label.
     */
    function analysisCalls() {
      // The filter box is a lens on this tab, not just a highlighter: the
      // note under the heading says the numbers follow what is on screen, so
      // they have to.
      var query = ($(".q").value || "").trim().toLowerCase();
      var calls = visibleCalls();
      if (!query) return calls;
      return calls.filter(function (n) { return textKey(n).indexOf(query) !== -1; });
    }

    function card(title, note, wide) {
      var el = document.createElement("div");
      el.className = "card" + (wide ? " wide" : "");
      el.innerHTML = "<h3>" + esc(title) + "</h3>" +
        (note ? '<div class="sub2">' + esc(note) + "</div>" : "");
      return el;
    }

    function bindHtmlTip(el, html) {
      el.addEventListener("mousemove", function (e) {
        tipEl.innerHTML = html;
        placeTip(e);
      });
      el.addEventListener("mouseleave", hideTip);
    }

    /* Horizontal bars. `parts` are the segments of one row, already coloured;
     * the row is the hit target, so a one-call bar hovers as easily as a
     * forty-call one. */
    function hBars(rows, max) {
      var box = document.createElement("div");
      rows.forEach(function (row) {
        var line = document.createElement("div");
        line.className = "hrow";
        var track = row.parts.map(function (part) {
          var width = max > 0 ? (part.value / max) * 100 : 0;
          return '<span class="hseg" style="width:' + width.toFixed(2) +
            "%;background:" + part.color + '"></span>';
        }).join("");
        line.innerHTML =
          '<span class="hlab">' + row.label +
          (row.sub ? "<small>" + row.sub + "</small>" : "") + "</span>" +
          '<span class="htrack">' + track + "</span>" +
          // The value at the tip: the documented place for a bar's own label,
          // and the reason the row needs no axis.
          '<span class="hval">' + esc(String(row.total)) + "</span>";
        if (row.tip) bindHtmlTip(line, row.tip);
        if (row.pick) {
          line.style.cursor = "pointer";
          line.addEventListener("click", row.pick);
        }
        box.appendChild(line);
      });
      return box;
    }

    /* Columns on one baseline. Only the tallest is labelled -- a number on
     * every column is chaos and goes unread; the rest are in the hover. */
    function columnChart(rows, options) {
      var opts = options || {};
      var box = document.createElement("div");
      box.className = "zeroline";
      var top = rows.reduce(function (a, r) { return Math.max(a, r.value); }, 0);

      var plot = document.createElement("div");
      plot.className = "cols";
      rows.forEach(function (row) {
        var slot = document.createElement("div");
        slot.className = "colslot";
        var height = top > 0 ? Math.max((row.value / top) * 100, row.value ? 2 : 0) : 0;
        slot.innerHTML =
          (row.value === top && top > 0
            ? '<span class="colcap">' + esc(String(row.value)) + "</span>" : "") +
          '<span class="colbar" style="height:' + height.toFixed(2) + '%"></span>';
        if (row.tip) bindHtmlTip(slot, row.tip);
        plot.appendChild(slot);
      });
      box.appendChild(plot);

      // The axis band lives inside the card, so the labels never push the
      // plot into a nested scrollbar of its own.
      var axis = document.createElement("div");
      axis.className = "colx";
      rows.forEach(function (row, i) {
        var cell = document.createElement("div");
        cell.className = "colxl";
        cell.textContent = row.tick != null ? row.tick
          : (i % Math.ceil(rows.length / 6) === 0 ? row.label : "");
        axis.appendChild(cell);
      });
      box.appendChild(axis);

      if (opts.zeroAt != null && rows.length) {
        // A real zero, marked with a solid hairline. Dashing it would read as
        // a threshold; this is a boundary in the data.
        var mark = document.createElement("span");
        mark.className = "zeromark";
        mark.style[startEdge()] = ((opts.zeroAt / rows.length) * 100).toFixed(2) + "%";
        mark.style.bottom = "22px";
        box.appendChild(mark);
        var tag = document.createElement("div");
        tag.className = "zerotag";
        tag.textContent = opts.zeroNote || "";
        box.appendChild(tag);
      }
      return box;
    }

    function median(values) {
      if (!values.length) return null;
      var sorted = values.slice().sort(function (a, b) { return a - b; });
      var middle = Math.floor(sorted.length / 2);
      return sorted.length % 2
        ? sorted[middle]
        : (sorted[middle - 1] + sorted[middle]) / 2;
    }

    /* Equal-width bins across the range of `values`. Returns the bins plus
     * where zero falls, so a chart that has a meaningful zero can mark it. */
    function bins(values, count) {
      if (!values.length) return { rows: [], zeroAt: null };
      var low = Math.min.apply(null, values), high = Math.max.apply(null, values);
      if (high === low) high = low + 1;
      var width = (high - low) / count;
      var counts = new Array(count).fill(0);
      values.forEach(function (value) {
        var index = Math.min(Math.floor((value - low) / width), count - 1);
        counts[index] += 1;
      });
      return {
        rows: counts.map(function (n, i) {
          return { from: low + i * width, to: low + (i + 1) * width, count: n };
        }),
        zeroAt: low < 0 && high > 0 ? (0 - low) / width : null,
      };
    }

    function pct(part, whole) {
      return whole > 0 ? Math.round((part / whole) * 100) + "%" : "—";
    }

    function tiles(items) {
      var box = document.createElement("div");
      box.className = "stats";
      box.style.marginBottom = "0";
      box.innerHTML = items.map(function (item) {
        return '<div class="stat" title="' + esc(item.hint || "") + '">' +
          '<div class="v">' + esc(item.value) + '</div><div class="k">' +
          esc(item.label) + "</div></div>";
      }).join("");
      return box;
    }

    function renderAnalysis() {
      panel.innerHTML = "";
      var calls = analysisCalls();

      var intro = card(T("an.title"), T("an.note"), true);
      panel.appendChild(intro);

      if (!calls.length) {
        intro.appendChild(Object.assign(document.createElement("div"), {
          className: "empty", textContent: T("an.empty"),
        }));
        return;
      }

      var grid = document.createElement("div");
      grid.className = "an";
      panel.appendChild(grid);

      // -- the headline numbers ---------------------------------------------
      var pairs = Object.create(null), runs = Object.create(null);
      var hours = new Array(24).fill(0);
      calls.forEach(function (n) {
        pairs[pairKey(n.caller, n.receiver)] = 1;
        hours[new Date(n.start * 1000).getUTCHours()] += 1;
        if (n.repeat_count > 1) {
          runs[n.__tree + "|" + pairKey(n.caller, n.receiver)] = 1;
        }
      });
      var busiest = hours.indexOf(Math.max.apply(null, hours));
      var scored = SCORES
        ? calls.filter(function (n) { return callScore(n.call_id) !== null; }).length
        : null;
      var spoken = hasSpeech()
        ? calls.filter(function (n) { return !!transcriptOf(n.call_id); }).length
        : null;

      var headline = [
        { label: T("an.kpi.pairs"), hint: T("an.kpi.pairs.t"),
          value: String(Object.keys(pairs).length) },
        { label: T("an.kpi.median"), hint: T("an.kpi.median.t"),
          value: dur(median(calls.map(function (n) { return n.duration_sec; }))) },
        { label: T("an.kpi.busiest"), hint: T("an.kpi.busiest.t"),
          value: pad(busiest) + ":00" },
        { label: T("an.kpi.repeats"), hint: T("an.kpi.repeats.t"),
          value: String(Object.keys(runs).length) },
      ];
      if (scored !== null) {
        headline.push({ label: T("an.kpi.scored"), hint: T("an.kpi.scored.t"),
                        value: pct(scored, calls.length) });
      }
      if (spoken !== null) {
        headline.push({ label: T("an.kpi.spoken"), hint: T("an.kpi.spoken.t"),
                        value: pct(spoken, calls.length) });
      }
      intro.appendChild(tiles(headline));

      // -- who carried the traffic ------------------------------------------
      // The one chart here whose series ARE the subject, so the one chart with
      // two colours -- and a legend, because colour-matching alone is never
      // the identity channel.
      var per = Object.create(null);
      calls.forEach(function (n) {
        (per[n.caller] || (per[n.caller] = { out: 0, "in": 0 })).out += 1;
        (per[n.receiver] || (per[n.receiver] = { out: 0, "in": 0 }))["in"] += 1;
      });
      var ranked = Object.keys(per).map(function (number) {
        return { number: number, out: per[number].out, "in": per[number]["in"],
                 total: per[number].out + per[number]["in"] };
      }).sort(function (a, b) {
        return b.total - a.total || (a.number < b.number ? -1 : 1);
      }).slice(0, 10);

      var partiesCard = card(T("an.parties"), T("an.parties.note"));
      var keys = document.createElement("div");
      keys.className = "keys";
      keys.innerHTML =
        '<span class="key"><i style="background:var(--series-1)"></i>' +
        esc(T("an.placed")) + "</span>" +
        '<span class="key"><i style="background:var(--series-2)"></i>' +
        esc(T("an.received")) + "</span>";
      partiesCard.appendChild(keys);
      var busiestCall = ranked.length ? ranked[0].total : 0;
      partiesCard.appendChild(hBars(ranked.map(function (row) {
        var name = displayFor(row.number, "");
        return {
          label: name ? "<bdi>" + esc(shortIdent(name)) + "</bdi>"
                      : numberHtml(row.number),
          sub: name ? numberHtml(row.number) : "",
          total: row.total,
          parts: [
            { value: row.out, color: "var(--series-1)" },
            { value: row["in"], color: "var(--series-2)" },
          ],
          tip: "<b>" + (name ? "<bdi>" + esc(name) + "</bdi>"
                             : numberHtml(row.number)) + "</b>" +
               '<div class="r"><span>' + esc(T("an.placed")) + "</span><span>" +
               row.out + "</span></div>" +
               '<div class="r"><span>' + esc(T("an.received")) + "</span><span>" +
               row["in"] + "</span></div>",
          pick: function () { pickNumber(row.number, null); },
        };
      }), busiestCall));
      grid.appendChild(partiesCard);

      // -- when it happened --------------------------------------------------
      var lo = Math.min.apply(null, calls.map(function (n) { return n.start; }));
      var hi = Math.max.apply(null, calls.map(function (n) { return n.end; }));
      var buckets = 20;
      var width = Math.max((hi - lo) / buckets, 1);
      var byBucket = new Array(buckets).fill(0);
      calls.forEach(function (n) {
        byBucket[Math.min(Math.floor((n.start - lo) / width), buckets - 1)] += 1;
      });
      var overDays = hi - lo > 2 * 86400;
      var whenCard = card(T("an.when"), T("an.when.note", { bucket: dur(width) }));
      whenCard.appendChild(columnChart(byBucket.map(function (count, i) {
        var at = lo + i * width;
        return {
          value: count,
          label: overDays ? day(at).slice(5) : clock(at).slice(0, 5),
          tip: "<b>" + esc(day(at) + " " + clock(at)) + "</b>" +
               '<div class="r"><span>' + esc(T("stat.calls")) + "</span><span>" +
               count + "</span></div>",
        };
      })));
      grid.appendChild(whenCard);

      // -- how closely calls followed one another ---------------------------
      var gaps = [];
      calls.forEach(function (n) {
        var parent = parentOf[n.__vid];
        if (parent) gaps.push(gapOf(parent, n, down));
      });
      if (gaps.length) {
        var gapBins = bins(gaps, 14);
        var gapCard = card(T("an.gaps"), T("an.gaps.note"));
        gapCard.appendChild(columnChart(gapBins.rows.map(function (b) {
          var label = (b.from < 0 ? "−" : "") + dur(Math.abs(b.from));
          return {
            value: b.count,
            label: label,
            tip: "<b>" + esc(T(b.from < 0 ? "an.gaps.overlap" : "an.gaps.after")) +
                 " " + esc(gapText(b.from)) + " – " + esc(gapText(b.to)) + "</b>" +
                 '<div class="r"><span>' + esc(T("stat.calls")) + "</span><span>" +
                 b.count + "</span></div>",
          };
        }), { zeroAt: gapBins.zeroAt, zeroNote: T("an.gaps.overlap") }));
        grid.appendChild(gapCard);
      }

      // -- how long they were ------------------------------------------------
      var lengths = calls.map(function (n) { return n.duration_sec; });
      var lengthBins = bins(lengths, 14);
      var durationCard = card(T("an.durations"), T("an.durations.note"));
      durationCard.appendChild(columnChart(lengthBins.rows.map(function (b) {
        return {
          value: b.count,
          label: dur(b.from),
          tip: "<b>" + esc(dur(b.from) + " – " + dur(b.to)) + "</b>" +
               '<div class="r"><span>' + esc(T("stat.calls")) + "</span><span>" +
               b.count + "</span></div>",
        };
      })));
      grid.appendChild(durationCard);

      // -- which logics are firing -------------------------------------------
      // A rule that fires on everything is not evidence, and one call cannot
      // tell you which rules those are. Across the calls on screen it is
      // obvious at a glance -- which is the whole reason this belongs here as
      // well as in a call's own details.
      var byLogic = Object.create(null);
      calls.forEach(function (n) {
        logicsOf(n.call_id).forEach(function (row) {
          var tally = byLogic[row.name] ||
            (byLogic[row.name] = { name: row.name, calls: 0, scored: 0,
                                   total: 0, high: null });
          tally.calls += 1;
          if (row.score !== null && row.score !== undefined) {
            tally.scored += 1;
            tally.total += row.score;
            if (tally.high === null || row.score > tally.high) {
              tally.high = row.score;
            }
          }
        });
      });
      var firing = Object.keys(byLogic).map(function (name) {
        return byLogic[name];
      }).sort(function (a, b) {
        return b.calls - a.calls || (a.name < b.name ? -1 : 1);
      });

      if (firing.length) {
        var logicCard = card(T("an.logics"),
                             T("an.logics.note", { total: calls.length }), true);
        var busiest = firing[0].calls;
        logicCard.appendChild(hBars(firing.slice(0, 12).map(function (row) {
          var mean = row.scored ? row.total / row.scored : null;
          return {
            label: "<bdi>" + esc(row.name) + "</bdi>",
            sub: mean === null
              ? esc(T("logic.fired"))
              : esc(T("an.logics.mean",
                      { score: Math.round(mean * 10) / 10 })),
            total: row.calls,
            // One hue: the bar length is the count, and colouring it by its
            // own value would spend the identity channel saying that twice.
            parts: [{ value: row.calls, color: "var(--series-1)" }],
            tip: "<b><bdi>" + esc(row.name) + "</bdi></b>" +
                 '<div class="r"><span>' + esc(T("an.logics.onCalls")) +
                 "</span><span>" + row.calls + " / " + calls.length + "</span></div>" +
                 (mean === null ? ""
                   : '<div class="r"><span>' + esc(T("an.logics.average")) +
                     "</span><span>" + (Math.round(mean * 10) / 10) +
                     "</span></div>" +
                     '<div class="r"><span>' + esc(T("an.logics.highest")) +
                     "</span><span>" + (Math.round(row.high * 10) / 10) +
                     "</span></div>"),
            // Clicking narrows everything to the calls that logic fired on --
            // the filter box already searches logic names, so this is just
            // typing it for you.
            pick: function () {
              var box = $(".q");
              box.value = box.value.trim() === row.name ? "" : row.name;
              applyFilter();
              renderAnalysis();
            },
          };
        }), busiest));
        grid.appendChild(logicCard);
      }

      // -- who called whom, as a grid ---------------------------------------
      // The one view here that is not a variant of the others. A matrix reads
      // reciprocity and one-sidedness immediately: A calling B twenty times
      // with nothing coming back is a shape you have to work out from a tree
      // and can simply see in a grid. Capped at the busiest eight parties --
      // past that the cells are too small to compare, which is the point of a
      // cap rather than a scrollbar.
      var axis = ranked.slice(0, 8).map(function (row) { return row.number; });
      if (axis.length > 1) {
        var between = Object.create(null), heaviest = 0;
        calls.forEach(function (n) {
          var key = n.caller + " " + n.receiver;
          between[key] = (between[key] || 0) + 1;
          if (between[key] > heaviest) heaviest = between[key];
        });
        var matrixCard = card(T("an.matrix"), T("an.matrix.note"), true);
        var grid2 = document.createElement("div");
        grid2.className = "mx";
        grid2.style.gridTemplateColumns =
          "minmax(64px, 132px) repeat(" + axis.length + ", minmax(18px, 1fr))";

        var shortOf = function (number) {
          var name = displayFor(number, "");
          return name ? shortIdent(name) : number.slice(-4);
        };

        grid2.appendChild(document.createElement("div"));   // corner
        axis.forEach(function (number) {
          var head = document.createElement("div");
          head.className = "mx-h";
          head.textContent = shortOf(number);
          head.title = number;
          grid2.appendChild(head);
        });

        axis.forEach(function (from) {
          var rowHead = document.createElement("div");
          rowHead.className = "mx-r";
          rowHead.textContent = shortOf(from);
          rowHead.title = from;
          grid2.appendChild(rowHead);

          axis.forEach(function (to) {
            var cell = document.createElement("div");
            var count = between[from + " " + to] || 0;
            if (from === to) {
              cell.className = "mx-c self";
              cell.title = T("an.matrix.self");
              grid2.appendChild(cell);
              return;
            }
            cell.className = "mx-c" + (count ? " on" : "");
            if (count) {
              // One hue, light to dark, over the ordinal depth ramp this page
              // already uses -- so "darker is more" means the same thing here
              // as everywhere else in it.
              var step = Math.min(
                MAXL, Math.round((1 - (count - 1) / Math.max(heaviest - 1, 1)) * MAXL)
              );
              cell.classList.add(layClass(step));
              cell.addEventListener("click", function () {
                var found = calls.filter(function (n) {
                  return n.caller === from && n.receiver === to;
                })[0];
                if (found) pickPair(found);
              });
            }
            bindHtmlTip(cell, count
              ? "<b>" + esc(T("an.matrix.tip", {
                  from: shortOf(from), to: shortOf(to), count: count })) + "</b>"
              : esc(T("an.matrix.none", {
                  from: shortOf(from), to: shortOf(to) })));
            grid2.appendChild(cell);
          });
        });
        matrixCard.appendChild(grid2);

        var mkey = document.createElement("div");
        mkey.className = "mxkey";
        mkey.innerHTML = "<span>" + esc(T("an.matrix.least")) + "</span>" +
          '<span class="mxramp" style="background:linear-gradient(to ' +
          (RTL ? "left" : "right") +
          ", var(--L4), var(--L3), var(--L2), var(--L1), var(--L0))\"></span>" +
          "<span>" + esc(T("an.matrix.most", { count: heaviest })) + "</span>";
        matrixCard.appendChild(mkey);
        grid.appendChild(matrixCard);
      }

      // -- which trees to open ----------------------------------------------
      // A table, not a chart: past about seven rows that all carry meaning, a
      // chart stops being the clearer form -- and this is also the table view
      // every chart above is allowed to lean on.
      var rows = [];
      data.forests.forEach(function (f) {
        visibleTrees(f).forEach(function (t) { rows.push(t); });
      });
      if (rows.length) {
        // The heading names the order the rows are in, so it follows it.
        var treesCard = card(T(sortBy === "time" ? "an.trees.time" : "an.trees"),
                             T("an.trees.note"), true);
        var biggest = rows.reduce(function (a, t) { return Math.max(a, t.calls); }, 0);
        var table = document.createElement("table");
        table.className = "atable";
        table.innerHTML = "<thead><tr>" +
          "<th>" + esc(T("an.th.tree")) + "</th>" +
          "<th>" + esc(T("an.th.seed")) + "</th>" +
          '<th class="barcell">' + esc(T("an.th.calls")) + "</th>" +
          "<th>" + esc(T("an.th.tiers")) + "</th>" +
          "<th>" + esc(T("an.th.width")) + "</th>" +
          (SCORES ? "<th>" + esc(T("an.th.score")) + "</th>" +
                    "<th>" + esc(T("an.th.coverage")) + "</th>" : "") +
          "</tr></thead><tbody>" +
          rows.map(function (t) {
            var s = t.__score;
            var scoredCell = "", coverCell = "";
            if (SCORES) {
              if (s && s.score !== null && s.score !== undefined) {
                var paint = scoreColor(s.score);
                scoredCell = '<td class="n"><span class="tscore" style="background:' +
                  paint.bg + ";color:" + paint.fg + '">' +
                  esc(String(Math.round(s.score * 10) / 10)) + "</span></td>";
                coverCell = '<td class="n">' + esc(T("an.coverage", {
                  scored: s.scored_calls, total: s.total_calls })) + "</td>";
              } else {
                var broken = s && s.state === "error";
                scoredCell = '<td class="n"><span class="tscore ' +
                  (broken ? "errored" : "unscored") + '">' +
                  esc(T(broken ? "score.errored" : "score.unscored")) +
                  "</span></td>";
                coverCell = '<td class="n">—</td>';
              }
            }
            return '<tr data-tree="' + esc(t.__key) + '">' +
              "<td>" + esc(T("tcap.tree", { index: t.__index })) + "</td>" +
              '<td class="n">' + numberHtml(t.__seed || "") + "</td>" +
              '<td class="barcell"><span class="minibar" style="display:block;width:' +
              (biggest ? (t.calls / biggest) * 100 : 0).toFixed(1) + '%"></span>' +
              '<span class="n" style="font-size:11px;color:var(--text-secondary)">' +
              t.calls + "</span></td>" +
              '<td class="n">' + (t.layers + 1) + "</td>" +
              '<td class="n">' + t.width + "</td>" +
              scoredCell + coverCell + "</tr>";
          }).join("") + "</tbody>";
        table.querySelectorAll("tbody tr").forEach(function (tr) {
          tr.addEventListener("click", function () { setFocus(tr.dataset.tree); });
        });
        treesCard.appendChild(table);
        grid.appendChild(treesCard);
      }
    }

    /* -- asking the host for a transcript ---------------------------------
     *
     * The standalone page carries what it was built with and can fetch
     * nothing: it makes no external requests, ever, and that is not a
     * limitation to work around but the reason it is usable at all where it
     * runs. Inside the app there IS a host -- the frame around this page --
     * and it can ask the API. So the two talk, and this side works either way:
     * with a host, a button; without one, a sentence saying so.
     */
    var speechHost = false;
    var fetching = Object.create(null);
    // Why a fetch failed, kept per call so the details panel can say it. The
    // panel is redrawn on every selection, so an error has to outlive the DOM
    // it was reported into.
    var speechErrors = Object.create(null);

    function canFetchSpeech() { return speechHost; }

    function askForSpeech(callId, button) {
      if (!speechHost || fetching[callId]) return;
      fetching[callId] = 1;
      delete speechErrors[callId];
      if (button) {
        button.disabled = true;
        button.textContent = T("speech.loading");
      }
      post({ type: "calltrees:transcript", call_id: callId });
    }

    function takeSpeech(callId, transcript, error) {
      delete fetching[callId];
      if (transcript) {
        if (!TRANSCRIPTS) {
          TRANSCRIPTS = Object.create(null);
          if (!TRANSCRIPT_META) TRANSCRIPT_META = { items: TRANSCRIPTS };
          data.transcripts = data.transcripts || TRANSCRIPT_META;
          data.transcripts.items = TRANSCRIPTS;
        }
        TRANSCRIPTS[callId] = transcript;
        // The analysis tab counts transcripts, and the details panel is about
        // to show one, so both are redrawn rather than just the panel.
        render();
        return;
      }
      speechErrors[callId] = error || "";
      renderInspector();
    }

    function post(message) {
      try {
        if (window.parent && window.parent !== window) {
          window.parent.postMessage(message, "*");
        }
      } catch (e) { /* no host, or a host that will not listen */ }
    }

    function renderTable() {
      var rows = visibleCalls().map(function (n) {
        var parent = parentOf[n.__vid];
        var gap = parent ? gapOf(parent, n, down) : null;
        return '<tr data-text="' + textKey(n) + '" data-vid="' + n.__vid + '">' +
          '<td><span class="sw ' + layClass(n.layer) + '"></span> ' + n.layer + "</td>" +
          "<td>" + partyCell(n.caller, displayFor(n.caller, n.caller_name)) + "</td>" +
          "<td>" + partyCell(n.receiver, displayFor(n.receiver, n.receiver_name)) +
          "</td>" +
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
      graph: renderGraph, cards: renderCards, tree: renderTree,
      timeline: renderTimeline, table: renderTable, analysis: renderAnalysis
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

    /* The scale is the service's, so the boxes are bounded by it and say so
     * -- a minimum of 500 on a 0..100 scale is a filter that hides everything
     * for no reason a reader can see. */
    function syncGrade() {
      [".x-gmin", ".x-gmax"].forEach(function (sel) {
        var box = $(sel);
        box.min = SCALE_MIN;
        box.max = SCALE_MAX;
      });
      $(".x-gmin").placeholder = SCALE_MIN;
      $(".x-gmax").placeholder = SCALE_MAX;

      // What the filter is doing, in things rather than in settings. A filter
      // that has hidden the whole forest looks exactly like a build that found
      // nothing, and the only difference on screen is this line.
      var trees = 0, shown = 0;
      data.forests.forEach(function (f) {
        trees += f.trees.length;
        shown += visibleTrees(f).length;
      });
      var text = "";
      if (gradeOn()) {
        text = grade.mode === "calls"
          ? T("grade.countCalls", { shown: visibleCalls().length,
                                    total: flat.length })
          : T("grade.countTrees", { shown: shown, total: trees });
      }
      $(".gcount").textContent = text;
      $(".gcount").classList.toggle("empty-hit", gradeOn() &&
        (grade.mode === "calls" ? !visibleCalls().length : !shown));
    }

    /* Where a call is a LINK rather than a row, the filter marks instead of
     * removing.
     *
     * A tree is a chain: take a call out of the middle of it and the two calls
     * either side appear to link to each other, which is a claim the data does
     * not make. So in the views where a call IS a row -- the table, the
     * analysis -- a filtered call is gone, and in the views where it is a line
     * between two numbers it is faded instead, still drawn, still clickable,
     * plainly not part of what you asked to see. */
    function applyGradeMarks() {
      var on = gradeOn() && grade.mode === "calls";
      root.querySelectorAll("[data-vid],[data-vids]").forEach(function (el) {
        var out = false;
        if (on) {
          var vids = el.dataset.vids
            ? el.dataset.vids.split(",") : [el.dataset.vid];
          out = vids.length > 0 && vids.every(function (v) {
            var n = flat[Number(v)];
            return !!n && !callInGrade(n);
          });
        }
        el.classList.toggle("gout", out);
      });
    }

    function readGrade() {
      var min = parseFloat($(".x-gmin").value);
      var max = parseFloat($(".x-gmax").value);
      grade.min = isNaN(min) ? null : min;
      grade.max = isNaN(max) ? null : max;
      grade.mode = $(".x-gmode").value === "calls" ? "calls" : "trees";
      grade.hideUnscored = $(".x-gunscored").checked;
      render();
    }

    function setAll(collapsed) {
      root.querySelectorAll(".tree li").forEach(function (li) {
        if (!li.querySelector("ul")) return;
        li.classList.toggle("collapsed", collapsed);
        var b = li.querySelector(".tw");
        if (b) { b.textContent = collapsed ? "+" : "−"; b.setAttribute("aria-expanded", String(!collapsed)); }
      });
    }

    /* Open every tree down to `layer` and fold everything below it. -1 is "all
     * of it", which is what the view does without being asked.
     *
     * This is the answer to a forest that is technically all on screen and
     * practically unreadable: the top two layers of forty trees is a shape you
     * can take in, and the twelfth layer of one of them is not something you
     * were looking for yet. */
    function setDepth(layer) {
      if (layer < 0) { setAll(false); return; }
      root.querySelectorAll(".tree li").forEach(function (li) {
        if (!li.querySelector("ul")) return;
        var node = li.querySelector(".node");
        var vid = node && node.dataset.vid;
        var at = vid == null ? 0 : (flat[Number(vid)] || {}).layer || 0;
        var shut = at >= layer;
        li.classList.toggle("collapsed", shut);
        var b = li.querySelector(".tw");
        if (b) {
          b.textContent = shut ? "+" : "−";
          b.setAttribute("aria-expanded", String(!shut));
        }
      });
    }

    function render() {
      renderers[view]();
      applyFilter();
      applyHighlight();   // a selection survives switching views
      var focusable = view !== "table";
      var drawn = view === "graph" || view === "cards";   // the two SVG views
      // Nothing to choose between without scores: the forest is already in
      // the order it happened, so a control offering that is a control that
      // does nothing. The grade filter is hidden for the same reason.
      $(".x-sortwrap").hidden = !SCORES;
      $(".gradebar").hidden = !SCORES;
      if (SCORES) syncGrade();
      applyGradeMarks();
      $(".x-expand").hidden = view !== "tree";
      $(".x-collapse").hidden = view !== "tree";
      $(".x-depthwrap").hidden = view !== "tree";
      $(".x-reset").hidden = !drawn || !Object.keys(moved).length;
      $(".x-zoom").hidden = !drawn;
      $(".x-zoom .zlevel").textContent = Math.round(zoom * 100) + "%";

      var chip = $(".focused");
      var one = focus ? treeByKey[focus] : null;
      chip.hidden = !one || !focusable;
      if (one) {
        chip.innerHTML = "<span>" + esc(T("tree.focused")) + "</span>" +
          "<b>" + esc(T("tcap.tree", { index: one.__index })) + "</b>" +
          '<button class="ghost x-unfocus" style="margin-inline-start:auto">' +
          esc(T("tree.showAll")) + "</button>";
        chip.querySelector(".x-unfocus").addEventListener("click", function () {
          focus = null;
          render();
        });
      }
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

    function showView(name) {
      view = name;
      root.querySelectorAll(".tabs button").forEach(function (x) {
        x.setAttribute("aria-selected", String(x.dataset.view === name));
      });
      hideTip();
      render();
    }

    root.querySelectorAll(".tabs button").forEach(function (b) {
      b.addEventListener("click", function () { showView(b.dataset.view); });
    });
    $(".q").addEventListener("input", function () {
      applyFilter();
      // The analysis tab is a lens rather than a highlighter: its numbers are
      // computed from the calls the filter leaves, so it has to be redrawn
      // rather than dimmed.
      if (view === "analysis") renderAnalysis();
    });
    $(".x-expand").addEventListener("click", function () {
      Object.keys(folded).forEach(function (k) { delete folded[k]; });
      $(".x-depth").value = "-1";
      render();
      setAll(false);
    });
    $(".x-collapse").addEventListener("click", function () {
      // Collapse means collapse: the branches inside each tree AND the trees
      // themselves. Folding only the branches leaves forty captions and forty
      // root rows, which is the same wall of text one notch quieter.
      data.forests.forEach(function (f) {
        f.trees.forEach(function (t) { folded[t.__key] = 1; });
      });
      render();
      setAll(true);
    });
    $(".x-depth").addEventListener("change", function () {
      setDepth(Number(this.value));
    });
    $(".x-sort").addEventListener("change", function () {
      setSort(this.value);
    });
    [".x-gmode", ".x-gmin", ".x-gmax", ".x-gunscored"].forEach(function (sel) {
      $(sel).addEventListener("input", readGrade);
      $(sel).addEventListener("change", readGrade);
    });
    $(".x-gclear").addEventListener("click", function () {
      $(".x-gmin").value = "";
      $(".x-gmax").value = "";
      $(".x-gunscored").checked = false;
      readGrade();
    });
    $(".x-details").addEventListener("click", function () {
      inspectorSet(this.getAttribute("aria-pressed") !== "true");
    });
    $(".x-reset").addEventListener("click", function () {
      Object.keys(moved).forEach(function (k) { delete moved[k]; });
      render();
    });
    $(".x-zin").addEventListener("click", function () { setZoom(zoom * 1.25); });
    $(".x-zout").addEventListener("click", function () { setZoom(zoom / 1.25); });
    $(".x-zfit").addEventListener("click", fitZoom);
    // The gesture people already use for zooming a canvas. Only with a
    // modifier, so an ordinary scroll still scrolls -- hijacking the wheel is
    // how a page stops being scrollable.
    panel.addEventListener("wheel", function (e) {
      if ((view !== "graph" && view !== "cards") || !(e.ctrlKey || e.metaKey)) return;
      if (!e.target.closest(".gcanvas")) return;
      e.preventDefault();
      setZoom(zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1));
    }, { passive: false });

    /* The inspector's own buttons, by delegation: its contents are rewritten
     * on every selection, and rebinding a handful of listeners each time is
     * work for nothing. */
    $(".insp").addEventListener("click", function (e) {
      // A tab in a merged run: move the panel onto another call of the same
      // run without touching the highlight, which is about the pair and is
      // already right. Not pickPair() -- that toggles, and a tab that closed
      // the panel when you pressed the one already open would be a trap.
      var tab = e.target.closest("[data-tab-call]");
      if (tab) {
        var picked = byId[tab.dataset.tabCall];
        if (picked && selection && selection.kind === "pair") {
          selection = { kind: "pair", key: selection.key, a: selection.a,
                        b: selection.b, call: picked.call_id };
          revealInTree(picked.__vid);
          applyHighlight();
        }
        return;
      }
      var go = e.target.closest("[data-go-call]");
      if (go) {
        var found = byId[go.dataset.goCall];
        if (found) { revealInTree(found.__vid); pickPair(found); }
        return;
      }
      var toTree = e.target.closest("[data-go-tree]");
      if (toTree) { pickTree(toTree.dataset.goTree); return; }
      var onlyTree = e.target.closest("[data-focus-tree]");
      if (onlyTree) { setFocus(onlyTree.dataset.focusTree); return; }
      var lang = e.target.closest("[data-speech-lang]");
      if (lang) {
        // A page preference rather than this call's: see `speechLang`. Only
        // the panel is redrawn, because nothing outside it reads the choice.
        speechLang = lang.dataset.speechLang;
        renderInspector();
        return;
      }
      var load = e.target.closest("[data-load-speech]");
      if (load) askForSpeech(load.dataset.loadSpeech, load);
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

    /* -- taking new data without losing the reader's place -----------------
     *
     * A build publishes its forest layer by layer, and the app pushes each one
     * in here. Replacing the page instead would work and would cost the
     * reader, every time a layer landed, the tab they were on, the numbers
     * they had dragged, the call they had selected, the filter they had typed
     * and where they had scrolled to -- which is precisely the moment they are
     * paying attention.
     *
     * So: the payload is swapped, everything derived from it is rebuilt, and
     * the view state (`view`, `moved`, `selection`, `focus`, `folded`, the
     * filter box) is deliberately NOT touched. A selection that no longer
     * points at anything is handled where it is read, not by clearing it here
     * -- a call that vanishes for one layer and comes back should not cost you
     * the thing you were looking at.
     */
    function update(next) {
      var scroller = panel.querySelector(".gcanvas");
      var at = scroller ? { x: scroller.scrollLeft, y: scroller.scrollTop } : null;
      ingest(next);
      renderHeader();
      render();
      if (at) {
        var again = panel.querySelector(".gcanvas");
        if (again) { again.scrollLeft = at.x; again.scrollTop = at.y; }
      }
    }

    /* The host frame's side of the conversation. Everything here is optional:
     * the standalone page never receives any of it and works exactly as it
     * always did, which is the whole point of the page being self-contained.
     *
     *   calltrees:host        the host announcing what it can do for us
     *   calltrees:data        a newer payload -- a layer landed, or the build
     *                         finished
     *   calltrees:transcript  the answer to something we asked for
     */
    window.addEventListener("message", function (e) {
      var message = e && e.data;
      if (!message || typeof message !== "object") return;
      if (message.type === "calltrees:data" && message.data) {
        update(message.data);
      } else if (message.type === "calltrees:host") {
        speechHost = !!message.transcripts;
        /* A host has a masthead of its own, so this page's title is a second
         * one saying the same thing -- a row of the reader's window that the
         * forest under it wanted. Marked only when there IS a host: the
         * downloaded file opens alone and keeps its title. */
        document.documentElement.classList.add("hosted");
        render();
      } else if (message.type === "calltrees:transcript") {
        takeSpeech(message.call_id, message.transcript, message.error);
      }
    });

    // The same two entry points a host can call directly, when it holds a
    // reference to the frame's window rather than talking through messages.
    window.updateViewer = update;
    root.updateViewer = update;

    ingest(data);
    renderHeader();
    inspectorSet(true);
    render();
    // Say hello, in case the host was listening before this page loaded.
    post({ type: "calltrees:ready" });
  };
})();
