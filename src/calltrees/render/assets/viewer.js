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

    var flat = [];
    data.forests.forEach(function (f) {
      f.trees.forEach(function walk(n) {
        flat.push(n);
        n.children.forEach(walk);
      });
    });

    var maxLayer = flat.length ? Math.max.apply(null, flat.map(function (n) { return n.layer; })) : 0;
    var t0 = flat.length ? Math.min.apply(null, flat.map(function (n) { return n.start; })) : 0;
    var t1 = flat.length ? Math.max.apply(null, flat.map(function (n) { return n.end; })) : 1;
    var span = Math.max(t1 - t0, 1);
    var M = data.meta || {};

    root.innerHTML =
      '<div class="sub"></div><div class="chips"></div><div class="stats"></div>' +
      '<div class="bar"><div class="tabs" role="tablist">' +
      '<button role="tab" aria-selected="true" data-view="tree">Tree</button>' +
      '<button role="tab" aria-selected="false" data-view="timeline">Timeline</button>' +
      '<button role="tab" aria-selected="false" data-view="table">Table</button></div>' +
      '<input type="search" class="q" placeholder="Filter by number or call id…" aria-label="Filter">' +
      '<button class="ghost x-expand">Expand all</button>' +
      '<button class="ghost x-collapse">Collapse all</button></div>' +
      '<div class="legend"></div><div class="panel"></div>';

    var $ = function (s) { return root.querySelector(s); };
    var panel = $(".panel");

    $(".sub").textContent = M.direction === "down"
      ? "Diverging — one number outwards to many, walking forwards in time."
      : "Converging — many callers into one number, walking backwards in time.";

    $(".chips").innerHTML = [
      ["range", M.start_time + " → " + M.end_time], ["window", dur(M.window)],
      ["max layers", M.max_layers], ["min call", dur(M.minimal_call_length)],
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
    if (truncated) tiles.push(["truncated", truncated]);
    $(".stats").innerHTML = tiles.map(function (kv) {
      return '<div class="stat"><div class="v">' + kv[1] + '</div><div class="k">' + kv[0] + "</div></div>";
    }).join("");

    // identity is never colour-alone: every layer is also named
    $(".legend").innerHTML = '<span>Layer</span><div class="items">' +
      Array.from({ length: maxLayer + 1 }, function (_, i) {
        return '<span class="item"><span class="sw ' + layClass(i) + '"></span>' +
          (i === 0 ? "0 (root)" : i) + "</span>";
      }).join("") + "</div>";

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
      var kids = n.children.length;
      row.innerHTML =
        '<button class="tw' + (kids ? "" : " leaf") + '" aria-expanded="true">' + (kids ? "−" : "") + "</button>" +
        '<span class="sw ' + layClass(n.layer) + '"></span>' +
        '<span class="num">' + esc(n.caller) + '</span><span class="arr">→</span>' +
        '<span class="num">' + esc(n.receiver) + "</span>" +
        '<span class="meta">' + clock(n.start) + " · " + dur(n.duration_sec) + "</span>" +
        '<span class="cid">#' + esc(n.call_id) + "</span>" +
        (n.truncated
          ? '<span class="trunc" title="children dropped by fan_out_limit">truncated</span>'
          : "");
      bindTip(row, n);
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
        return '<tr data-text="' + textKey(n) + '">' +
          '<td><span class="sw ' + layClass(n.layer) + '"></span> ' + n.layer + "</td>" +
          '<td class="n">' + esc(n.caller) + '</td><td class="n">' + esc(n.receiver) + "</td>" +
          '<td class="n">' + day(n.start) + " " + clock(n.start) + "</td>" +
          '<td class="n">' + clock(n.end) + "</td>" +
          '<td class="n">' + dur(n.duration_sec) + "</td>" +
          '<td class="n">' + esc(n.call_id) + "</td></tr>";
      }).join("");
      panel.innerHTML = "<table><thead><tr><th>Layer</th><th>Caller</th><th>Receiver</th>" +
        "<th>Start (UTC)</th><th>End</th><th>Duration</th><th>Call id</th></tr></thead>" +
        "<tbody>" + rows + "</tbody></table>";
    }

    var view = "tree";
    var renderers = { tree: renderTree, timeline: renderTimeline, table: renderTable };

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
