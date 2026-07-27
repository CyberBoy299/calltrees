/* Call-tree viewer: owns its styles and builds its whole UI into a container.
 *
 * Single source of truth for rendering. visualize.py inlines this file into the
 * standalone HTML output; sandbox.html loads it with a plain <script src>.
 *
 *   renderViewer(data, rootElement)
 *
 * data = { meta: {...}, forests: [ { seed, trees: [node] } ] }
 * node = { call_id, caller, receiver, start, end, duration_sec, layer, children }
 * start/end are epoch seconds.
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

  .viz-root .bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:12px; }
  .viz-root .tabs { display:flex; gap:2px; background:var(--surface-1);
    border:1px solid var(--border); border-radius:8px; padding:2px; }
  .viz-root .tabs button { font:inherit; font-size:13px; border:0; background:transparent;
    cursor:pointer; color:var(--text-secondary); padding:5px 13px; border-radius:6px; }
  .viz-root .tabs button[aria-selected="true"] { background:var(--plane); color:var(--text-primary); font-weight:600; }
  .viz-root input[type="search"] { font:inherit; font-size:13px; padding:6px 11px; min-width:190px;
    border:1px solid var(--border); border-radius:8px; background:var(--surface-1); color:var(--text-primary); }
  .viz-root .ghost { font:inherit; font-size:12px; cursor:pointer; padding:6px 11px;
    border:1px solid var(--border); border-radius:8px; background:var(--surface-1); color:var(--text-secondary); }
  .viz-root .ghost:hover { color:var(--text-primary); }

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
  .viz-root .seed-h { font-size:13px; font-weight:600; margin:0 0 2px; }
  .viz-root .seed-s { font-size:12px; color:var(--muted); margin-bottom:12px; }
  .viz-root .seed + .seed { margin-top:20px; padding-top:18px; border-top:1px solid var(--grid); }

  .viz-root .tree ul { list-style:none; margin:0; padding-left:20px; }
  .viz-root .tree > ul { padding-left:0; }
  .viz-root .tree li { position:relative; padding-left:20px; }
  .viz-root .tree > ul > li { padding-left:0; }
  .viz-root .tree ul ul li::before { content:""; position:absolute; left:0; top:0; bottom:0;
    border-left:1px solid var(--grid); }
  .viz-root .tree ul ul li:last-child::before { bottom:auto; height:16px; }
  .viz-root .tree ul ul li::after { content:""; position:absolute; left:0; top:16px;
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
  .viz-root .num { font-variant-numeric:tabular-nums; font-weight:600; }
  .viz-root .arr { color:var(--muted); }
  .viz-root .meta { color:var(--text-secondary); font-size:12px; font-variant-numeric:tabular-nums; }
  .viz-root .cid { color:var(--muted); font-size:11px; }
  /* status amber + an explicit label: truncation must never be silent */
  .viz-root .trunc { font-size:10.5px; font-weight:600; color:#0b0b0b;
    background:#fab219; border-radius:999px; padding:1px 8px; white-space:nowrap; }

  .viz-root .tl { position:relative; }
  .viz-root .axis { position:relative; height:20px; margin-left:var(--lw);
    border-bottom:1px solid var(--baseline); }
  .viz-root .tick { position:absolute; top:0; font-size:11px; color:var(--muted);
    transform:translateX(-50%); white-space:nowrap; font-variant-numeric:tabular-nums; }
  .viz-root .rows { position:relative; padding-top:6px; }
  .viz-root .gridlines { position:absolute; left:var(--lw); right:0; top:0; bottom:0; pointer-events:none; }
  .viz-root .gl { position:absolute; top:0; bottom:0; width:1px; background:var(--grid); }
  .viz-root .trow { display:flex; align-items:center; height:24px; position:relative; }
  .viz-root .trow:hover { background:var(--hit); }
  .viz-root .tlabel { width:var(--lw); flex:none; font-size:12px; white-space:nowrap;
    overflow:hidden; text-overflow:ellipsis; padding-right:12px;
    color:var(--text-secondary); font-variant-numeric:tabular-nums; }
  .viz-root .track { position:relative; flex:1; height:100%; }
  .viz-root .tbar { position:absolute; top:6px; height:12px; border-radius:4px;
    min-width:4px; box-shadow:0 0 0 2px var(--surface-1); }

  .viz-root table { border-collapse:collapse; width:100%; font-size:12.5px; }
  .viz-root th, .viz-root td { text-align:left; padding:6px 10px;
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
  .viz-tip .r { display:flex; justify-content:space-between; gap:14px; }
  .viz-tip .r span:first-child { opacity:.6; }
  .viz-tip .r span:last-child { font-variant-numeric:tabular-nums; }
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
    letter-spacing:.05em; align-self:center; padding-right:10px; margin-right:4px;
    border-right:1px solid var(--grid); white-space:nowrap; }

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

  /* -- lineage: the chain from a call back to the seed -- */
  .viz-root .node.anc, .viz-root .trow.anc, .viz-root tr.anc { background:var(--hit); }
  .viz-root .node.sel, .viz-root .trow.sel, .viz-root tr.sel {
    background:var(--hit); box-shadow:inset 2px 0 0 var(--text-primary); }
  .viz-root .lineage { font-size:12px; color:var(--text-secondary); margin-bottom:12px;
    padding:8px 12px; background:var(--surface-1); border:1px solid var(--border);
    border-radius:10px; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .viz-root .lineage b { color:var(--text-primary); font-variant-numeric:tabular-nums; }
  .viz-root .lineage .hop { display:inline-flex; align-items:center; gap:5px; }
  .viz-root .lineage .sep { color:var(--muted); }

  /* -- node-link graph -- */
  .viz-root .graph { display:block; overflow:visible; }
  .viz-root .graph .edge { fill:none; stroke:var(--baseline); stroke-width:1.25px; }
  .viz-root .graph .edge.anc { stroke:var(--text-primary); stroke-width:2px; }
  .viz-root .graph .elabel { font-size:10px; fill:var(--muted); font-variant-numeric:tabular-nums; }
  .viz-root .graph .gnode { cursor:pointer; }
  .viz-root .graph .gbox { rx:7; ry:7; fill:var(--surface-1); stroke:var(--border); stroke-width:1px; }
  .viz-root .graph .gnode.anc .gbox { stroke:var(--text-primary); stroke-width:1.5px; }
  .viz-root .graph .gnode.sel .gbox { stroke:var(--text-primary); stroke-width:2.5px; }
  .viz-root .graph .gnode.dim { opacity:.3; }
  .viz-root .graph .gdot { r:4.5; }
  .viz-root .graph .glabel { font-size:11.5px; fill:var(--text-primary); font-weight:600;
    font-variant-numeric:tabular-nums; }
  .viz-root .graph .gsub { font-size:10px; fill:var(--muted); font-variant-numeric:tabular-nums; }
  .viz-root .graph .gtrunc { font-size:9.5px; font-weight:700; fill:#0b0b0b; }
  .viz-root .graph .gtruncbg { fill:#fab219; rx:6; ry:6; }
  .viz-root .graph .gnode.hit .gbox { stroke:var(--text-primary); stroke-width:1.5px; }
  /* SVG paints with fill, not background -- the ramp needs both spellings */
  .viz-root .graph .lay-0{fill:var(--L0)} .viz-root .graph .lay-1{fill:var(--L1)}
  .viz-root .graph .lay-2{fill:var(--L2)} .viz-root .graph .lay-3{fill:var(--L3)}
  .viz-root .graph .lay-4{fill:var(--L4)}
  `;

  var MAXL = 4; // ramp has 5 steps; deeper layers clamp to the last

  function pad(n) { return String(n).padStart(2, "0"); }
  function clock(s) {
    var d = new Date(s * 1000);
    return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()) + ":" + pad(d.getUTCSeconds());
  }
  function day(s) { return new Date(s * 1000).toISOString().slice(0, 10); }
  function dur(s) {
    if (s == null) return "—";
    if (s < 60) return Math.round(s) + "s";
    var m = Math.floor(s / 60), r = Math.round(s % 60);
    return m + "m" + (r ? " " + r + "s" : "");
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

  /* Widest tier of ONE tree -- the same measure minimal_tree_width filters on.
   * Deliberately not the widest tier of the whole forest: two unrelated trees
   * that happen to share a layer are not one wide tree, and reporting them as
   * such would not match what the filter did. */
  function treeWidth(n) {
    var per = Object.create(null), max = 0;
    (function walk(x) {
      per[x.layer] = (per[x.layer] || 0) + 1;
      if (per[x.layer] > max) max = per[x.layer];
      x.children.forEach(walk);
    })(n);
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

  window.renderViewer = function (data, root) {
    ensureStyles();
    var tipEl = ensureTip();
    root.classList.add("viz-root");

    // Every node gets a stable id and a link to its parent, so a call can be
    // traced back to the seed from whichever view you are looking at.
    var flat = [], parentOf = Object.create(null);
    data.forests.forEach(function (f) {
      f.trees.forEach(function (t) {
        (function walk(n, parent) {
          n.__vid = flat.length;
          flat.push(n);
          if (parent) parentOf[n.__vid] = parent;
          n.children.forEach(function (c) { walk(c, n); });
        })(t, null);
      });
    });

    var maxLayer = flat.length ? Math.max.apply(null, flat.map(function (n) { return n.layer; })) : 0;
    var t0 = flat.length ? Math.min.apply(null, flat.map(function (n) { return n.start; })) : 0;
    var t1 = flat.length ? Math.max.apply(null, flat.map(function (n) { return n.end; })) : 1;
    var span = Math.max(t1 - t0, 1);
    var M = data.meta || {};
    var down = M.direction === "down";

    root.innerHTML =
      '<div class="sub"></div><div class="chips"></div><div class="stats"></div>' +
      '<div class="profile"></div>' +
      '<div class="bar"><div class="tabs" role="tablist">' +
      '<button role="tab" aria-selected="true" data-view="tree">Tree</button>' +
      '<button role="tab" aria-selected="false" data-view="graph">Graph</button>' +
      '<button role="tab" aria-selected="false" data-view="timeline">Timeline</button>' +
      '<button role="tab" aria-selected="false" data-view="table">Table</button></div>' +
      '<input type="search" class="q" placeholder="Filter by number or call id…" aria-label="Filter">' +
      '<button class="ghost x-expand">Expand all</button>' +
      '<button class="ghost x-collapse">Collapse all</button></div>' +
      '<div class="legend"></div><div class="lineage" hidden></div><div class="panel"></div>';

    var $ = function (s) { return root.querySelector(s); };
    var panel = $(".panel");

    $(".sub").textContent = M.direction === "down"
      ? "Diverging — one number outwards to many, walking forwards in time."
      : "Converging — many callers into one number, walking backwards in time.";

    $(".chips").innerHTML = [
      ["range", M.start_time + " → " + M.end_time], ["window", dur(M.window)],
      ["max layers", M.max_layers], ["min call", dur(M.minimal_call_length)],
      ["min layers", M.minimal_tree_layers || undefined],
      ["min width", M.minimal_tree_width || undefined],
      ["direction", M.direction === "down" ? "one → many" : "many → one"]
    ].filter(function (kv) { return kv[1] !== undefined; })
      .map(function (kv) { return '<span class="chip">' + kv[0] + " <b>" + esc(kv[1]) + "</b></span>"; })
      .join("");

    var numbers = {};
    flat.forEach(function (n) { numbers[n.caller] = 1; numbers[n.receiver] = 1; });
    var truncated = flat.filter(function (n) { return n.truncated; }).length;
    var tiles = [
      ["calls", flat.length],
      ["trees", data.forests.reduce(function (a, f) { return a + f.trees.length; }, 0)],
      ["depth", flat.length ? maxLayer + 1 : 0],
      ["numbers", Object.keys(numbers).length],
      ["span", flat.length ? dur(span) : "—"]
    ];
    var perLayer = [];
    flat.forEach(function (n) { perLayer[n.layer] = (perLayer[n.layer] || 0) + 1; });
    var tallest = perLayer.length ? Math.max.apply(null, perLayer) : 0;

    var widest = 0;
    data.forests.forEach(function (f) {
      f.trees.forEach(function (t) { widest = Math.max(widest, treeWidth(t)); });
    });
    tiles.push(["width", widest, "widest tier of any single tree -- what minimal_tree_width filters on"]);
    if (truncated) tiles.push(["truncated", truncated, "nodes whose children were dropped by fan_out_limit"]);
    if (M.trees_filtered) {
      tiles.push(["filtered", M.trees_filtered, "trees dropped for being below the minimum layers or width"]);
    }
    $(".stats").innerHTML = tiles.map(function (kv) {
      return '<div class="stat"' + (kv[2] ? ' title="' + esc(kv[2]) + '"' : "") + '>' +
        '<div class="v">' + kv[1] + '</div><div class="k">' + kv[0] + "</div></div>";
    }).join("");

    // Calls per layer: how the forest fans out, and where it stops.
    if (flat.length) {
      $(".profile").innerHTML = '<span class="ptitle">calls per layer</span>' +
        perLayer.map(function (count, layer) {
          var h = Math.max(Math.round((count / tallest) * 42), 2);
          return '<div class="pcol" title="layer ' + layer + ": " + count + ' call(s)">' +
            '<span class="pn">' + count + "</span>" +
            '<span class="pbar ' + layClass(layer) + '" style="height:' + h + 'px"></span>' +
            '<span class="pl">L' + layer + "</span></div>";
        }).join("");
    } else {
      $(".profile").hidden = true;
    }

    // identity is never colour-alone: every layer is also named
    $(".legend").innerHTML = '<span>Layer</span><div class="items">' +
      Array.from({ length: maxLayer + 1 }, function (_, i) {
        return '<span class="item"><span class="sw ' + layClass(i) + '"></span>' +
          (i === 0 ? "0 (root)" : i) + "</span>";
      }).join("") + "</div>" +
      '<span style="margin-left:auto">Click any call to trace it back to the seed.</span>';

    function showTip(e, n) {
      tipEl.innerHTML = "<b>" + esc(n.caller) + " → " + esc(n.receiver) + "</b>" +
        [["start", clock(n.start)], ["end", clock(n.end)], ["duration", dur(n.duration_sec)],
         ["layer", n.layer], ["call id", esc(n.call_id)]]
          .map(function (kv) { return '<div class="r"><span>' + kv[0] + "</span><span>" + kv[1] + "</span></div>"; })
          .join("");
      tipEl.style.opacity = 1;
      tipEl.style.left = Math.min(e.clientX + 14, window.innerWidth - 290) + "px";
      tipEl.style.top = Math.min(e.clientY + 14, window.innerHeight - tipEl.offsetHeight - 10) + "px";
    }
    function hideTip() { tipEl.style.opacity = 0; }
    function bindTip(el, n) {
      el.addEventListener("mousemove", function (e) { showTip(e, n); });
      el.addEventListener("mouseleave", hideTip);
    }
    function textKey(n) { return (n.caller + " " + n.receiver + " " + n.call_id).toLowerCase(); }

    // -- lineage: one selected call, and the chain of hops back to the seed ---

    var selected = null;   // __vid, or null for nothing selected

    function ancestry(n) {
      var chain = [], cur = n;
      while (cur) { chain.unshift(cur); cur = parentOf[cur.__vid]; }
      return chain;
    }

    function renderLineage(chain) {
      var el = $(".lineage");
      if (!chain.length) { el.hidden = true; el.innerHTML = ""; return; }
      var seed = down ? chain[0].caller : chain[0].receiver;
      var hops = chain.map(function (n, i) {
        var hop = '<span class="hop"><span class="sw ' + layClass(n.layer) + '"></span><b>' +
          esc(pivotOf(n, down)) + "</b></span>";
        if (i === 0) return hop;
        var g = gapOf(chain[i - 1], n, down);
        return '<span class="sep">—' + (g < 0 ? " overlap " : " ") + gapText(g) + "—</span>" + hop;
      });
      el.hidden = false;
      el.innerHTML = "<span>lineage</span>" +
        '<span class="hop"><b>' + esc(seed) + "</b></span>" +
        '<span class="sep">' + (down ? "→" : "←") + "</span>" + hops.join("") +
        '<span class="sep">· ' + (chain.length - 1) + " hop(s) from the seed call</span>" +
        '<button class="ghost x-clear" style="margin-left:auto">Clear</button>';
      el.querySelector(".x-clear").addEventListener("click", function () {
        selected = null;
        applyLineage();
      });
    }

    function applyLineage() {
      var chain = selected == null ? [] : ancestry(flat[selected]);
      var inChain = Object.create(null);
      chain.forEach(function (n) { inChain[n.__vid] = 1; });

      root.querySelectorAll("[data-vid]").forEach(function (el) {
        var vid = Number(el.dataset.vid);
        el.classList.toggle("sel", vid === selected);
        el.classList.toggle("anc", !!inChain[vid] && vid !== selected);
      });
      // An edge is on the chain when the call it leads INTO is.
      root.querySelectorAll("[data-evid]").forEach(function (el) {
        el.classList.toggle("anc", !!inChain[Number(el.dataset.evid)]);
      });
      renderLineage(chain);
    }

    function pick(vid) {
      selected = selected === vid ? null : vid;
      if (selected != null) {   // never leave the selection hidden inside a collapsed branch
        var el = root.querySelector('.tree [data-vid="' + selected + '"]');
        var li = el ? el.closest("li") : null;
        while (li) {
          li.classList.remove("collapsed");
          var b = li.querySelector(".tw");
          if (b) { b.textContent = "−"; b.setAttribute("aria-expanded", "true"); }
          li = li.parentElement ? li.parentElement.closest("li") : null;
        }
      }
      applyLineage();
    }

    function bindPick(el, n) {
      el.addEventListener("click", function (e) {
        if (e.target.closest(".tw")) return;   // the collapse toggle is not a selection
        pick(n.__vid);
      });
    }

    function seedBlock(f, body) {
      var wrap = document.createElement("div");
      wrap.className = "seed";
      var count = f.trees.reduce(function (a, t) { return a + countNodes(t); }, 0);
      wrap.innerHTML = '<div class="seed-h">' + esc(f.seed) + "</div>" +
        '<div class="seed-s">' + f.trees.length + " tree(s) · " + count + " call(s)</div>";
      wrap.appendChild(body);
      return wrap;
    }

    function treeLi(n) {
      var li = document.createElement("li");
      var row = document.createElement("div");
      row.className = "node";
      row.dataset.text = textKey(n);
      row.dataset.vid = n.__vid;
      var kids = n.children.length;
      var parent = parentOf[n.__vid];
      var gap = parent ? gapOf(parent, n, down) : null;
      row.innerHTML =
        '<button class="tw' + (kids ? "" : " leaf") + '" aria-expanded="true">' + (kids ? "−" : "") + "</button>" +
        '<span class="sw ' + layClass(n.layer) + '"></span>' +
        '<span class="num">' + esc(n.caller) + '</span><span class="arr">→</span>' +
        '<span class="num">' + esc(n.receiver) + "</span>" +
        '<span class="meta">' + clock(n.start) + " · " + dur(n.duration_sec) + "</span>" +
        (gap === null ? ""
          : '<span class="gap' + (gap < 0 ? " ov" : "") + '" title="' +
            (gap < 0 ? "overlapped its parent call by " + gapText(-gap)
                     : "followed its parent call after " + gapText(gap)) +
            '">' + (gap < 0 ? "overlap " : "+") + gapText(gap) + "</span>") +
        (kids
          ? '<span class="kids" title="calls in this subtree, and how deep it runs">' +
            (countNodes(n) - 1) + " below · " + (subDepth(n) - 1) + " deep</span>"
          : "") +
        '<span class="cid">#' + esc(n.call_id) + "</span>" +
        (n.truncated
          ? '<span class="trunc" title="children dropped by fan_out_limit">truncated</span>'
          : "");
      bindTip(row, n);
      bindPick(row, n);
      li.appendChild(row);
      if (kids) {
        var ul = document.createElement("ul");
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
          box.innerHTML = '<div class="empty">No calls in this time range.</div>';
        } else {
          var ul = document.createElement("ul");
          f.trees.forEach(function (t) { ul.appendChild(treeLi(t)); });
          box.appendChild(ul);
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
    var NODE_W = 150, NODE_H = 30, DX = 236, DY = 38, PAD = 12;

    function svgEl(name, attrs) {
      var el = document.createElementNS(SVGNS, name);
      for (var k in attrs) el.setAttribute(k, attrs[k]);
      return el;
    }

    function layout(trees) {
      var slot = 0, placed = [];
      function place(n, parent) {
        var rec = { n: n, parent: parent, depth: n.layer, y: 0 };
        placed.push(rec);
        if (!n.children.length) {
          rec.y = slot;
          slot += 1;
        } else {
          var kids = n.children.map(function (c) { return place(c, rec); });
          rec.y = (kids[0].y + kids[kids.length - 1].y) / 2;   // centred on its children
        }
        return rec;
      }
      trees.forEach(function (t) { place(t, null); slot += 0.7; });  // breathing room between trees
      return { placed: placed, rows: slot };
    }

    function renderGraph() {
      panel.innerHTML = "";
      data.forests.forEach(function (f) {
        var box = document.createElement("div");
        if (!f.trees.length) {
          box.innerHTML = '<div class="empty">No calls in this time range.</div>';
          panel.appendChild(seedBlock(f, box));
          return;
        }
        var L = layout(f.trees);
        var maxDepth = Math.max.apply(null, L.placed.map(function (r) { return r.depth; }));
        var w = PAD * 2 + NODE_W + maxDepth * DX;
        var h = PAD * 2 + Math.max(L.rows, 1) * DY;
        var s = svgEl("svg", {
          "class": "graph", width: w, height: h, viewBox: "0 0 " + w + " " + h,
          role: "img", "aria-label": "Call tree for seed " + f.seed
        });

        function X(r) { return PAD + r.depth * DX; }
        function Y(r) { return PAD + r.y * DY + NODE_H / 2; }

        // Edges first, so the node boxes paint over them.
        L.placed.forEach(function (r) {
          if (!r.parent) return;
          var x1 = X(r.parent) + NODE_W, y1 = Y(r.parent), x2 = X(r), y2 = Y(r);
          var mx = (x1 + x2) / 2;
          s.appendChild(svgEl("path", {
            "class": "edge", "data-evid": r.n.__vid,
            d: "M" + x1 + "," + y1 + "C" + mx + "," + y1 + " " + mx + "," + y2 + " " + x2 + "," + y2
          }));
          var g = gapOf(r.parent.n, r.n, down);
          var label = svgEl("text", {
            "class": "elabel", x: mx, y: (y1 + y2) / 2 - 5, "text-anchor": "middle"
          });
          label.textContent = (g < 0 ? "overlap " : "+") + gapText(g);
          s.appendChild(label);
        });

        L.placed.forEach(function (r) {
          var n = r.n, x = X(r), y = PAD + r.y * DY;
          var g = svgEl("g", { "class": "gnode", "data-vid": n.__vid, "data-text": textKey(n) });
          g.appendChild(svgEl("rect", { "class": "gbox", x: x, y: y, width: NODE_W, height: NODE_H }));
          g.appendChild(svgEl("circle", {
            "class": "gdot " + layClass(n.layer), cx: x + 13, cy: y + NODE_H / 2, r: 4.5
          }));
          var name = svgEl("text", { "class": "glabel", x: x + 24, y: y + 13 });
          name.textContent = pivotOf(n, down);
          var sub = svgEl("text", { "class": "gsub", x: x + 24, y: y + 24 });
          sub.textContent = clock(n.start) + " · " + dur(n.duration_sec);
          g.appendChild(name);
          g.appendChild(sub);
          if (n.truncated) {
            g.appendChild(svgEl("rect", {
              "class": "gtruncbg", x: x + NODE_W - 36, y: y + 4, width: 32, height: 12
            }));
            var badge = svgEl("text", {
              "class": "gtrunc", x: x + NODE_W - 20, y: y + 13, "text-anchor": "middle"
            });
            badge.textContent = "trunc";
            g.appendChild(badge);
          }
          bindTip(g, n);
          bindPick(g, n);
          s.appendChild(g);
        });

        box.appendChild(s);
        panel.appendChild(seedBlock(f, box));
      });
    }

    function renderTimeline() {
      panel.innerHTML = "";
      data.forests.forEach(function (f) {
        var box = document.createElement("div");
        box.className = "tl";
        box.style.setProperty("--lw", "270px");
        if (!f.trees.length) {
          box.innerHTML = '<div class="empty">No calls in this time range.</div>';
          panel.appendChild(seedBlock(f, box));
          return;
        }
        var axis = document.createElement("div"); axis.className = "axis";
        var rows = document.createElement("div"); rows.className = "rows";
        var grid = document.createElement("div"); grid.className = "gridlines";
        for (var i = 0; i <= 5; i++) {
          var p = i / 5;
          var tk = document.createElement("div");
          tk.className = "tick"; tk.style.left = p * 100 + "%";
          tk.textContent = clock(t0 + p * span);
          axis.appendChild(tk);
          var gl = document.createElement("div");
          gl.className = "gl"; gl.style.left = p * 100 + "%";
          grid.appendChild(gl);
        }
        rows.appendChild(grid);
        f.trees.forEach(function (t) {
          (function walk(n) {
            var row = document.createElement("div");
            row.className = "trow";
            row.dataset.text = textKey(n);
            row.dataset.vid = n.__vid;
            var label = document.createElement("div");
            label.className = "tlabel";
            label.style.paddingLeft = n.layer * 12 + "px";
            label.textContent = n.caller + " → " + n.receiver;
            var track = document.createElement("div");
            track.className = "track";
            var bar = document.createElement("div");
            bar.className = "tbar " + layClass(n.layer);
            bar.style.left = ((n.start - t0) / span) * 100 + "%";
            bar.style.width = Math.max(((n.end - n.start) / span) * 100, 0.4) + "%";
            track.appendChild(bar);
            row.appendChild(label); row.appendChild(track);
            bindTip(row, n);
            bindPick(row, n);
            rows.appendChild(row);
            n.children.forEach(walk);
          })(t);
        });
        box.appendChild(axis); box.appendChild(rows);
        panel.appendChild(seedBlock(f, box));
      });
    }

    function renderTable() {
      var rows = flat.map(function (n) {
        var parent = parentOf[n.__vid];
        var gap = parent ? gapOf(parent, n, down) : null;
        return '<tr data-text="' + textKey(n) + '" data-vid="' + n.__vid + '">' +
          '<td><span class="sw ' + layClass(n.layer) + '"></span> ' + n.layer + "</td>" +
          '<td class="n">' + esc(n.caller) + '</td><td class="n">' + esc(n.receiver) + "</td>" +
          '<td class="n">' + day(n.start) + " " + clock(n.start) + "</td>" +
          '<td class="n">' + clock(n.end) + "</td>" +
          '<td class="n">' + dur(n.duration_sec) + "</td>" +
          '<td class="n">' + (gap === null ? "—"
            : '<span class="gap' + (gap < 0 ? " ov" : "") + '">' + gapText(gap) + "</span>") + "</td>" +
          '<td class="n">' + esc(n.call_id) + "</td></tr>";
      }).join("");
      panel.innerHTML = "<table><thead><tr><th>Layer</th><th>Caller</th><th>Receiver</th>" +
        "<th>Start (UTC)</th><th>End</th><th>Duration</th>" +
        '<th title="gap to the parent call; negative means the calls overlapped">Gap</th>' +
        "<th>Call id</th></tr></thead><tbody>" + rows + "</tbody></table>";
      panel.querySelectorAll("tbody tr").forEach(function (tr) {
        var n = flat[Number(tr.dataset.vid)];
        bindTip(tr, n);
        bindPick(tr, n);
      });
    }

    var view = "tree";
    var renderers = {
      tree: renderTree, graph: renderGraph, timeline: renderTimeline, table: renderTable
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
      applyLineage();   // a selection survives switching views
      $(".x-expand").hidden = view !== "tree";
      $(".x-collapse").hidden = view !== "tree";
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

    render();
  };
})();
